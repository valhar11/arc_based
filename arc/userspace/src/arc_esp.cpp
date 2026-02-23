/*
 *
 * Build: cmake --build build --target arc_esp
 * Usage: ./arc_esp [--debug] [--verbose]
 *   --debug    Show moderately useful diagnostics
 *   --verbose  Show all debug output (implies --debug)
 */

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <vector>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <chrono>
#include <thread>
#include <atomic>
#include <mutex>
#include <algorithm>
#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <dirent.h>
#include <signal.h>
#include <immintrin.h>
#include <cinttypes>  // For PRIu64

#include "arc_decrypt.h"
#include "arc_offsets.h"
#include "../common/memreader_ioctl.h"

static uint64_t g_base = 0;
using ArcOffsets::is_valid_heap_ptr;

// Screen dimensions (should match your monitor)
constexpr int SCREEN_W = 3840;
constexpr int SCREEN_H = 2160;

// =============================================================================
// Constants (replacing magic numbers)
// =============================================================================

constexpr int MIN_ACTORS_VALID = 10;           // Minimum actors for valid level
constexpr int MAX_ACTORS_VALID = 10000;        // Maximum actors for valid level
constexpr float MIN_WORLD_TIME = 10.0f;        // Minimum valid world time
constexpr float MAX_WORLD_TIME = 100000.0f;    // Maximum valid world time
constexpr float LOCAL_PLAYER_DIST_THRESHOLD = 5.0f;  // Meters to detect local player
constexpr int DISCOVERY_FRAME_COUNT = 60;      // Frames before finalizing vtable discovery
constexpr int DEBUG_LOG_INTERVAL = 300;        // Frames between debug logs (~5 sec at 60fps)
constexpr int DEBUG_LOG_INTERVAL_SLOW = 600;   // Frames between slow debug logs (~10 sec)
constexpr double CLIP_W_EPSILON = 0.001;       // Threshold for clip space W rejection

// =============================================================================
// Bone Decryption Constants (from hunchclient-v3 / forum pg60-61)
// =============================================================================

constexpr int BONE_ENCRYPTED_SEED_OFF = 0x7B0;      // Mesh + offset for encrypted seed (16 bytes)
constexpr int BONE_READ_INDEX_OFF = 0x7FC;          // Mesh + offset for read index (int32)
constexpr uint32_t BONE_SHUFFLE_KEY_RVA = 0xA9A4B00; // Base + RVA for shuffle key
constexpr uint64_t BONE_XOR_CONSTANT = 0x4834C6DEA02581C7ULL;
constexpr int COMPONENT_TO_WORLD_OFF = 0x320;       // Mesh->ComponentToWorld (FTransform)

// Bone indices from Arc Raiders SDK
constexpr int BONE_HEAD = 7;
constexpr int BONE_NECK = 6;
constexpr int BONE_CHEST = 4;      // Spine3
constexpr int BONE_PELVIS = 1;
constexpr int BONE_SHOULDER_L = 8;
constexpr int BONE_ELBOW_L = 9;
constexpr int BONE_HAND_L = 10;
constexpr int BONE_SHOULDER_R = 42;
constexpr int BONE_ELBOW_R = 43;
constexpr int BONE_HAND_R = 44;
constexpr int BONE_HIP_L = 65;
constexpr int BONE_KNEE_L = 66;
constexpr int BONE_FOOT_L = 67;
constexpr int BONE_HIP_R = 69;
constexpr int BONE_KNEE_R = 70;
constexpr int BONE_FOOT_R = 71;

// Bones we want to read (subset for ESP - head, chest, pelvis for aim, plus limbs for skeleton)
constexpr int BONES_TO_READ[] = {1, 4, 6, 7, 8, 9, 10, 42, 43, 44, 65, 66, 67, 69, 70, 71};
constexpr int NUM_BONES_TO_READ = sizeof(BONES_TO_READ) / sizeof(BONES_TO_READ[0]);
constexpr int MAX_BONE_INDEX = 72;  // Need to read up to bone 71

// =============================================================================
// Configuration
// =============================================================================

struct Config {
    bool show_bots = true;
    bool show_players = true;
    bool show_loot = true;
    bool show_containers = true;
    bool show_snaplines = true;
    float max_distance = 500.0f;
    int temporal_smoothing_frames = 10;  // Keep actors visible for N extra frames to prevent flickering
};

static Config g_config;

// Debug output levels
static bool g_debug_mode = false;    // --debug: moderately useful diagnostics
static bool g_verbose_mode = false;  // --verbose: all debug output

static std::atomic<bool> g_running{true};

// =============================================================================
// Memory Reader
// =============================================================================

class MemReader {
public:
    bool open(pid_t pid) {
        fd_ = ::open("/dev/memreader", O_RDWR);
        if (fd_ < 0) {
            perror("Failed to open /dev/memreader");
            return false;
        }
        pid_ = pid;
        return true;
    }

    void close() {
        if (fd_ >= 0) {
            ::close(fd_);
            fd_ = -1;
        }
    }

    bool read(uint64_t addr, void* buf, size_t size) {
        if (fd_ < 0 || size == 0) return false;

        struct memreader_read_request req = {};
        req.pid = pid_;
        req.address = addr;
        req.size = size;
        req.buffer = buf;

        int ret = ioctl(fd_, MEMREADER_READ_MEMORY, &req);
        if (ret < 0) return false;

        read_count_++;
        return true;
    }

    template<typename T>
    T read(uint64_t addr, bool* success = nullptr) {
        T val = {};
        bool ok = read(addr, &val, sizeof(T));
        if (success) *success = ok;
        return val;
    }

    // Scatter-gather read: multiple addresses in single ioctl
    // Returns number of successful reads
    int scatter_read(memreader_sg_entry* entries, int num_entries) {
        if (fd_ < 0 || num_entries <= 0) return 0;

        struct memreader_scatter_read req = {};
        req.pid = pid_;
        req.num_entries = num_entries;
        req.entries = entries;

        int ret = ioctl(fd_, MEMREADER_SCATTER_READ, &req);
        if (ret < 0) return 0;

        read_count_ += ret;  // Count successful reads
        return ret;
    }

    uint64_t read_count() const { return read_count_; }
    pid_t pid() const { return pid_; }

private:
    int fd_ = -1;
    pid_t pid_ = 0;
    uint64_t read_count_ = 0;
};

static MemReader g_mem;

// =============================================================================
// TCP Server
// =============================================================================

class TCPServer {
public:
    bool start(int port) {
        server_fd_ = socket(AF_INET, SOCK_STREAM, 0);
        if (server_fd_ < 0) return false;

        int opt = 1;
        setsockopt(server_fd_, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

        struct sockaddr_in addr = {};
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = inet_addr("127.0.0.1");
        addr.sin_port = htons(port);

        if (bind(server_fd_, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
            ::close(server_fd_);
            return false;
        }

        if (listen(server_fd_, 5) < 0) {
            ::close(server_fd_);
            return false;
        }

        fcntl(server_fd_, F_SETFL, O_NONBLOCK);
        return true;
    }

    void stop() {
        std::lock_guard<std::mutex> lock(mutex_);
        for (int fd : clients_) ::close(fd);
        clients_.clear();
        if (server_fd_ >= 0) {
            ::close(server_fd_);
            server_fd_ = -1;
        }
    }

    void accept_clients() {
        struct sockaddr_in client_addr;
        socklen_t len = sizeof(client_addr);
        int client_fd = accept(server_fd_, (struct sockaddr*)&client_addr, &len);
        if (client_fd >= 0) {
            fcntl(client_fd, F_SETFL, O_NONBLOCK);
            std::lock_guard<std::mutex> lock(mutex_);
            clients_.push_back(client_fd);
            printf("[+] Client connected. Total: %zu\n", clients_.size());
        }
    }

    void broadcast(const std::string& data) {
        std::lock_guard<std::mutex> lock(mutex_);
        std::vector<int> dead;

        for (int fd : clients_) {
            // Temporarily make socket blocking for reliable send
            int flags = fcntl(fd, F_GETFL, 0);
            fcntl(fd, F_SETFL, flags & ~O_NONBLOCK);

            // Send all data with blocking socket
            size_t total_sent = 0;
            size_t remaining = data.size();
            bool send_failed = false;

            while (remaining > 0) {
                ssize_t sent = send(fd, data.c_str() + total_sent, remaining, MSG_NOSIGNAL);
                if (sent > 0) {
                    total_sent += sent;
                    remaining -= sent;
                } else if (sent <= 0) {
                    // Error or connection closed
                    send_failed = true;
                    break;
                }
            }

            // Restore non-blocking for receive
            fcntl(fd, F_SETFL, flags);

            if (send_failed) {
                dead.push_back(fd);
            }
        }

        for (int fd : dead) {
            ::close(fd);
            auto it = std::find(clients_.begin(), clients_.end(), fd);
            if (it != clients_.end()) clients_.erase(it);
            printf("[*] Client disconnected. Total: %zu\n", clients_.size());
        }
    }

    size_t client_count() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return clients_.size();
    }

private:
    int server_fd_ = -1;
    std::vector<int> clients_;
    mutable std::mutex mutex_;
};

static TCPServer g_server;

// =============================================================================
// Math Types
// =============================================================================

struct FVector {
    double x = 0, y = 0, z = 0;

    FVector operator-(const FVector& o) const { return {x - o.x, y - o.y, z - o.z}; }
    FVector operator+(const FVector& o) const { return {x + o.x, y + o.y, z + o.z}; }
    FVector operator*(double s) const { return {x * s, y * s, z * s}; }
    double length() const { return sqrt(x*x + y*y + z*z); }
};

struct FVector2D {
    float x = 0, y = 0;
    bool valid = false;
};

// Bone screen position with world coordinates (for skeleton rendering)
struct BonePos {
    float sx = 0, sy = 0;      // Screen position
    double wx = 0, wy = 0, wz = 0; // World position
    bool valid = false;
};

struct FMatrix {
    double m[4][4] = {};

    FVector transform(const FVector& v) const {
        return {
            m[0][0]*v.x + m[1][0]*v.y + m[2][0]*v.z + m[3][0],
            m[0][1]*v.x + m[1][1]*v.y + m[2][1]*v.z + m[3][1],
            m[0][2]*v.x + m[1][2]*v.y + m[2][2]*v.z + m[3][2]
        };
    }
};

// =============================================================================
// Auto-Calibration Config (forward declaration)
// =============================================================================

struct CalibrationConfig {
    int uworld_offset = -1;         // Offset from intermediate pointer to UWorld (-1 = direct level)
    int camera_offset = 480;        // Offset within ViewInfo to camera position
    int actors_offset = 0x108;      // Offset within Level to actors TArray
    bool valid = false;
};

static CalibrationConfig g_calibration;
static uint64_t g_uworld_ptr = 0;   // Cached UWorld pointer (for ViewInfo)
static uint64_t g_level_ptr = 0;    // Cached Level pointer (for actors)

// =============================================================================
// View Projection Matrix
// =============================================================================

FMatrix g_view_proj;
bool g_view_proj_valid = false;
FVector g_camera_pos = {};  // Camera/view origin for distance calculation

bool read_view_projection_matrix(uint64_t uworld) {
    // Try both ViewInfo offsets and use whichever has valid data
    // Jan 20 forum says 0x1E8, but some builds may use 0x198
    static int viewinfo_offset = -1;  // Cache which offset works
    static int viewinfo_debug_count = 0;

    uint64_t arr_ptr = 0;

    if (viewinfo_offset < 0) {
        // Discovery: try both offsets
        uint64_t ptr_new = g_mem.read<uint64_t>(uworld + ArcOffsets::UWorld::VIEW_INFO);      // 0x1E8
        uint64_t ptr_old = g_mem.read<uint64_t>(uworld + ArcOffsets::UWorld::VIEW_INFO_OLD);  // 0x198

        bool valid_new = is_valid_heap_ptr(ptr_new);
        bool valid_old = is_valid_heap_ptr(ptr_old);

        // Debug output during discovery
        if (g_verbose_mode && viewinfo_debug_count++ < 5) {
            printf("[VIEWINFO] Discovery: 0x1E8->0x%lx (valid=%d), 0x198->0x%lx (valid=%d)\n",
                   ptr_new, valid_new ? 1 : 0, ptr_old, valid_old ? 1 : 0);
        }

        // Prefer new offset (0x1E8) if valid, else fall back to old (0x198)
        if (valid_new) {
            viewinfo_offset = ArcOffsets::UWorld::VIEW_INFO;
            arr_ptr = ptr_new;
            if (g_verbose_mode) printf("[VIEWINFO] Using offset 0x%X (Jan 20 forum doc)\n", viewinfo_offset);
        } else if (valid_old) {
            viewinfo_offset = ArcOffsets::UWorld::VIEW_INFO_OLD;
            arr_ptr = ptr_old;
            if (g_verbose_mode) printf("[VIEWINFO] Using offset 0x%X (alternate/old)\n", viewinfo_offset);
        } else {
            if (g_verbose_mode) printf("[VIEWINFO] ERROR: Neither offset valid!\n");
            return false;
        }
    } else {
        arr_ptr = g_mem.read<uint64_t>(uworld + viewinfo_offset);
        if (!is_valid_heap_ptr(arr_ptr)) return false;
    }

    // Read ViewOrigin at calibrated offset
    double view_origin[3];
    if (g_mem.read(arr_ptr + g_calibration.camera_offset, view_origin, 24)) {
        g_camera_pos.x = view_origin[0];
        g_camera_pos.y = view_origin[1];
        g_camera_pos.z = view_origin[2];
    }

    // ViewProjectionMatrix is the 3rd matrix (offset 256) - 4x4 doubles
    double data[16];
    if (!g_mem.read(arr_ptr + 256, data, 128)) return false;

    // Column-major to row-accessible
    for (int col = 0; col < 4; col++) {
        for (int row = 0; row < 4; row++) {
            g_view_proj.m[col][row] = data[col * 4 + row];
        }
    }

    g_view_proj_valid = true;
    return true;
}

// =============================================================================
// Auto-Calibration System
// =============================================================================
// Handles game updates/restarts by automatically finding correct offsets

// Validate that a pointer looks like UWorld (has valid Level with back-reference)
bool validate_uworld(uint64_t candidate) {
    if (!is_valid_heap_ptr(candidate)) return false;

    uint64_t level = g_mem.read<uint64_t>(candidate + ArcOffsets::UWorld::PERSISTENT_LEVEL);
    if (!is_valid_heap_ptr(level)) return false;

    uint64_t owning = g_mem.read<uint64_t>(level + ArcOffsets::ULevel::OWNING_WORLD);
    return (owning == candidate);
}

// Check if current calibration is still valid
bool is_calibration_valid() {
    if (!g_calibration.valid) return false;
    if (!is_valid_heap_ptr(g_uworld_ptr)) return false;
    if (!is_valid_heap_ptr(g_level_ptr)) return false;

    // Verify UWorld still has valid back-reference
    if (!validate_uworld(g_uworld_ptr)) return false;

    // Verify actors array is still readable with retry logic
    // Transient read failures should not trigger recalibration
    constexpr int MAX_VALIDATION_RETRIES = 3;

    for (int retry = 0; retry < MAX_VALIDATION_RETRIES; retry++) {
        uint64_t actors_data = g_mem.read<uint64_t>(g_level_ptr + g_calibration.actors_offset);
        uint32_t actors_count = g_mem.read<uint32_t>(g_level_ptr + g_calibration.actors_offset + 8);

        if (is_valid_heap_ptr(actors_data) && actors_count >= MIN_ACTORS_VALID && actors_count <= MAX_ACTORS_VALID) {
            return true;  // Valid calibration
        }

        // Brief pause before retry (100 microseconds)
        if (retry < MAX_VALIDATION_RETRIES - 1) {
            std::this_thread::sleep_for(std::chrono::microseconds(100));
        }
    }

    return false;  // Failed after all retries
}

// Validate that a pointer looks like Level (has valid actors array)
bool validate_level(uint64_t candidate, int& out_actors_offset) {
    if (!is_valid_heap_ptr(candidate)) return false;

    // Try common actor offsets
    static const int ACTOR_OFFSETS[] = {0x108, 0x110, 0x118, 0x100, 0xF8};

    for (int off : ACTOR_OFFSETS) {
        uint64_t actors_data = g_mem.read<uint64_t>(candidate + off);
        uint32_t actors_count = g_mem.read<uint32_t>(candidate + off + 8);

        if (is_valid_heap_ptr(actors_data) && actors_count > MIN_ACTORS_VALID && actors_count < MAX_ACTORS_VALID) {
            // Validate first few actor pointers
            uint64_t test_actors[3];
            if (g_mem.read(actors_data, test_actors, sizeof(test_actors))) {
                int valid_count = 0;
                for (int i = 0; i < 3; i++) {
                    if (is_valid_heap_ptr(test_actors[i])) valid_count++;
                }
                if (valid_count >= 2) {
                    out_actors_offset = off;
                    return true;
                }
            }
        }
    }
    return false;
}

// Scan ViewInfo for camera position offset
int scan_camera_offset(uint64_t viewinfo_ptr) {
    double scan[128];  // 1024 bytes
    if (!g_mem.read(viewinfo_ptr, scan, sizeof(scan))) return 480;

    int best_offset = -1;
    for (int i = 0; i < 128; i += 3) {
        // Look for FVector3d where all components are in reasonable world range
        if (fabs(scan[i]) > 1000 && fabs(scan[i]) < 2000000 &&
            fabs(scan[i+1]) > 1000 && fabs(scan[i+1]) < 2000000 &&
            fabs(scan[i+2]) > 1000 && fabs(scan[i+2]) < 2000000) {
            // Prefer offsets where Z is negative (matches typical world coordinates)
            if (scan[i+2] < 0 && best_offset < 0) {
                best_offset = i * 8;
            }
        }
    }
    return (best_offset >= 0) ? best_offset : 480;
}

// Full calibration scan - finds UWorld, Level, and offsets
bool calibrate(uint64_t /*base*/, uint64_t ptr1) {
    printf("[CALIBRATE] Starting auto-calibration...\n");

    g_calibration = {};  // Reset

    if (!is_valid_heap_ptr(ptr1)) {
        printf("[CALIBRATE] ERROR: Intermediate pointer invalid (0x%lx)\n", ptr1);
        return false;
    }

    // Strategy 1: ptr1 is intermediate, ptr1+offset -> UWorld
    printf("[CALIBRATE] Trying Method 1: ptr1 + offset -> UWorld\n");
    for (int off = 0; off <= 0x200; off += 8) {
        uint64_t candidate = g_mem.read<uint64_t>(ptr1 + off);
        if (validate_uworld(candidate)) {
            uint64_t level = g_mem.read<uint64_t>(candidate + ArcOffsets::UWorld::PERSISTENT_LEVEL);
            int actors_off = 0x108;
            if (validate_level(level, actors_off)) {
                printf("[CALIBRATE] SUCCESS: UWorld at ptr1+0x%X (0x%lx), Level at 0x%lx, actors at +0x%X\n",
                       off, candidate, level, actors_off);
                g_calibration.uworld_offset = off;
                g_calibration.actors_offset = actors_off;
                g_uworld_ptr = candidate;
                g_level_ptr = level;
                g_calibration.valid = true;

                // Camera offset: try known working value (480) first, fallback to scan
                uint64_t viewinfo_new = g_mem.read<uint64_t>(candidate + ArcOffsets::UWorld::VIEW_INFO);
                uint64_t viewinfo_old = g_mem.read<uint64_t>(candidate + ArcOffsets::UWorld::VIEW_INFO_OLD);
                uint64_t viewinfo = is_valid_heap_ptr(viewinfo_new) ? viewinfo_new : viewinfo_old;
                if (is_valid_heap_ptr(viewinfo)) {
                    // Validate known offset (480) by checking if it has reasonable world coordinates
                    double test_pos[3];
                    if (g_mem.read(viewinfo + 480, test_pos, 24)) {
                        // Check if values look like world coordinates (large, non-zero)
                        if (fabs(test_pos[0]) > 1000 && fabs(test_pos[0]) < 2000000 &&
                            fabs(test_pos[1]) > 1000 && fabs(test_pos[1]) < 2000000) {
                            g_calibration.camera_offset = 480;
                            printf("[CALIBRATE] Camera offset: 0x1E0 (known value validated)\n");
                        } else {
                            // Fallback to scan
                            g_calibration.camera_offset = scan_camera_offset(viewinfo);
                            printf("[CALIBRATE] Camera offset: 0x%X (auto-scanned)\n", g_calibration.camera_offset);
                        }
                    }
                }
                return true;
            }
        }
    }

    // Strategy 2: ptr1 IS the Level directly
    printf("[CALIBRATE] Trying Method 2: ptr1 IS Level directly\n");
    int actors_off = 0x108;
    if (validate_level(ptr1, actors_off)) {
        // Find UWorld via Level->OwningWorld
        uint64_t uworld = g_mem.read<uint64_t>(ptr1 + ArcOffsets::ULevel::OWNING_WORLD);
        if (validate_uworld(uworld)) {
            printf("[CALIBRATE] SUCCESS: Level at ptr1 (0x%lx), UWorld at 0x%lx, actors at +0x%X\n",
                   ptr1, uworld, actors_off);
            g_calibration.uworld_offset = -1;  // -1 means direct level mode
            g_calibration.actors_offset = actors_off;
            g_uworld_ptr = uworld;
            g_level_ptr = ptr1;
            g_calibration.valid = true;

            // Camera offset: try known working value (480) first, fallback to scan
            uint64_t viewinfo_new = g_mem.read<uint64_t>(uworld + ArcOffsets::UWorld::VIEW_INFO);
            uint64_t viewinfo_old = g_mem.read<uint64_t>(uworld + ArcOffsets::UWorld::VIEW_INFO_OLD);
            uint64_t viewinfo = is_valid_heap_ptr(viewinfo_new) ? viewinfo_new : viewinfo_old;
            if (is_valid_heap_ptr(viewinfo)) {
                double test_pos[3];
                if (g_mem.read(viewinfo + 480, test_pos, 24)) {
                    if (fabs(test_pos[0]) > 1000 && fabs(test_pos[0]) < 2000000 &&
                        fabs(test_pos[1]) > 1000 && fabs(test_pos[1]) < 2000000) {
                        g_calibration.camera_offset = 480;
                        printf("[CALIBRATE] Camera offset: 0x1E0 (known value validated)\n");
                    } else {
                        g_calibration.camera_offset = scan_camera_offset(viewinfo);
                        printf("[CALIBRATE] Camera offset: 0x%X (auto-scanned)\n", g_calibration.camera_offset);
                    }
                }
            }
            return true;
        } else {
            printf("[CALIBRATE] Level found but no valid UWorld back-reference\n");
        }
    }

    printf("[CALIBRATE] FAILED: Could not find valid UWorld/Level chain\n");
    return false;
}

// =============================================================================
// Visibility Check System
// =============================================================================
// Formula: (UWorld->Time - Actor->LastRenderTime) < 0.06f
// If true, the actor was recently rendered (visible to local player)

float g_world_time = 0.0f;
int g_world_time_offset = -1;  // Will be scanned

void update_world_time(uint64_t uworld) {
    // Scan for world time offset if not found
    // Note: thread_local for potential future multi-threading safety
    static thread_local int scan_count = 0;
    static thread_local float last_scan_values[64] = {};

    if (g_world_time_offset < 0 && scan_count < 10) {
        // Scan UWorld for floats that look like time (positive, reasonable range)
        float scan[64];
        if (g_mem.read(uworld + 0x180, scan, sizeof(scan))) {
            if (scan_count == 0) {
                // First scan - save values
                memcpy(last_scan_values, scan, sizeof(scan));
                if (g_verbose_mode) printf("[VIS] Scanning for WorldTime (waiting for values to change)...\n");
            } else {
                // Compare with previous scan - time should increase
                if (g_verbose_mode) printf("[VIS] Scanning for WorldTime (candidates that increased):\n");
                for (int i = 0; i < 64; i++) {
                    float delta = scan[i] - last_scan_values[i];
                    // Time should be positive, increasing, and reasonable rate (~1.0/sec)
                    if (scan[i] > MIN_WORLD_TIME && scan[i] < MAX_WORLD_TIME && delta > 0.01f && delta < 5.0f) {
                        int off = 0x180 + i * 4;
                        if (g_verbose_mode) printf("  offset 0x%X: %.3f (delta=+%.3f)\n", off, scan[i], delta);
                        if (g_world_time_offset < 0) g_world_time_offset = off;
                    }
                }
                memcpy(last_scan_values, scan, sizeof(scan));
            }
        }
        scan_count++;
    }

    // Read world time from found offset (or default 0x1A0)
    int off = (g_world_time_offset >= 0) ? g_world_time_offset : 0x1A0;
    g_world_time = g_mem.read<float>(uworld + off);

    // Debug: print world time once per second
    static thread_local int wt_dbg = 0;
    if (g_verbose_mode && wt_dbg++ % DEBUG_LOG_INTERVAL == 0) {
        printf("[VIS] WorldTime=%.3f (from UWorld+0x%X)\n", g_world_time, off);
    }
}

bool check_actor_visible(uint64_t actor) {
    // Skip if we haven't found valid world time yet
    if (g_world_time < 1.0f) return false;

    // Actor last render time at offset 0x1C8
    float last_render = g_mem.read<float>(actor + 0x1C8);
    float delta = g_world_time - last_render;

    // Visible if rendered within last 60ms
    return delta >= 0.0f && delta < 0.06f;
}

// =============================================================================
// Local Player Detection
// =============================================================================

uint64_t g_local_pawn = 0;

uint64_t decrypt_game_instance(uint64_t uworld) {
    // Jan 20, 2026: Updated algorithm from forum pg58.txt post #1154
    // Key changes:
    //   - Offset: UWorld+0x2A0 (was 0x2E0)
    //   - Shuffle key: base+0xAF231F0 (was 0xAF0C930)
    //   - Rotation: 16-bit ROL by 2 (was 32-bit ROL by 17)
    //   - XOR constant: 0x1554577E835E9F4 (was 0x4834C6DEA02581C7)
    uint8_t tmp1[16], tmp2[16];
    if (!g_mem.read(uworld + 0x2A0, tmp1, 16)) return 0;
    if (!g_mem.read(g_base + 0xAF231F0, tmp2, 16)) return 0;

    // Debug: print raw encrypted data
    static thread_local int gi_dbg = 0;
    if (g_verbose_mode && gi_dbg++ % DEBUG_LOG_INTERVAL_SLOW == 0) {
        printf("[GI DEBUG] uworld=0x%lx base=0x%lx\n", uworld, g_base);
        printf("[GI DEBUG] tmp1 (uworld+0x2A0): %02x%02x%02x%02x %02x%02x%02x%02x\n",
               tmp1[0], tmp1[1], tmp1[2], tmp1[3], tmp1[4], tmp1[5], tmp1[6], tmp1[7]);
        printf("[GI DEBUG] tmp2 (base+0xAF231F0): %02x%02x%02x%02x %02x%02x%02x%02x\n",
               tmp2[0], tmp2[1], tmp2[2], tmp2[3], tmp2[4], tmp2[5], tmp2[6], tmp2[7]);
        fflush(stdout);
    }

    // PSHUFB shuffle
    __m128i v1 = _mm_loadu_si128((const __m128i*)tmp1);
    __m128i v2 = _mm_loadu_si128((const __m128i*)tmp2);
    __m128i shuffled = _mm_shuffle_epi8(v1, v2);

    // Jan 20: 16-bit ROL by 2 (slli_epi16 by 2, srli_epi16 by 14)
    // This operates on each 16-bit element independently
    __m128i rotated = _mm_or_si128(
        _mm_slli_epi16(shuffled, 2),
        _mm_srli_epi16(shuffled, 14)
    );

    uint64_t v6 = _mm_cvtsi128_si64(rotated);
    constexpr uint64_t kConst = 0x1554577E835E9F4ULL;

    // Special case: if result equals constant, return uworld itself
    if (v6 == kConst) {
        return uworld;
    }

    return v6 ^ kConst;
}

uint64_t get_local_pawn(uint64_t uworld) {
    uint64_t gi = decrypt_game_instance(uworld);

    // Debug local pawn chain
    static thread_local int lp_dbg = 0;
    bool do_dbg = g_verbose_mode && (lp_dbg++ % DEBUG_LOG_INTERVAL_SLOW == 0);

    if (do_dbg) printf("[LP CHAIN] gi=0x%lx valid=%d\n", gi, is_valid_heap_ptr(gi) ? 1 : 0);
    if (!is_valid_heap_ptr(gi)) return 0;

    // LocalPlayers array
    uint64_t lp_array = g_mem.read<uint64_t>(gi + ArcOffsets::GameInstance::LOCAL_PLAYERS);
    if (do_dbg) printf("[LP CHAIN] lp_array=0x%lx (gi+0x%x) valid=%d\n",
                       lp_array, ArcOffsets::GameInstance::LOCAL_PLAYERS, is_valid_heap_ptr(lp_array) ? 1 : 0);
    if (!is_valid_heap_ptr(lp_array)) return 0;

    uint64_t lp = g_mem.read<uint64_t>(lp_array);
    if (do_dbg) printf("[LP CHAIN] lp=0x%lx valid=%d\n", lp, is_valid_heap_ptr(lp) ? 1 : 0);
    if (!is_valid_heap_ptr(lp)) return 0;

    uint64_t pc = g_mem.read<uint64_t>(lp + ArcOffsets::LocalPlayer::PLAYER_CONTROLLER);
    if (do_dbg) printf("[LP CHAIN] pc=0x%lx (lp+0x%x) valid=%d\n",
                       pc, ArcOffsets::LocalPlayer::PLAYER_CONTROLLER, is_valid_heap_ptr(pc) ? 1 : 0);
    if (!is_valid_heap_ptr(pc)) {
        return 0;
    }

    uint64_t pawn = g_mem.read<uint64_t>(pc + ArcOffsets::PlayerController::PAWN);
    if (do_dbg) {
        printf("[LP CHAIN] pawn=0x%lx (pc+0x%x) valid=%d\n",
               pawn, ArcOffsets::PlayerController::PAWN, is_valid_heap_ptr(pawn) ? 1 : 0);
        fflush(stdout);
    }
    return pawn;
}

// =============================================================================
// Alternative Local Player Detection (bypasses broken GameInstance decryption)
// =============================================================================
// Scans player actors to find one with bIsLocalPlayerController flag set
// This works even when GameInstance decryption is broken

uint64_t find_local_player_from_actors(const std::vector<uint64_t>& player_actors) {
    static thread_local int scan_dbg = 0;
    static thread_local bool first_call = true;

    // Use faster interval (every ~5 sec instead of ~10 sec) for debugging
    bool do_dbg = g_verbose_mode && ((scan_dbg++ % DEBUG_LOG_INTERVAL == 0) || first_call);

    if (do_dbg && first_call) {
        printf("[SCAN-LOCAL] First call! %zu actors to scan\n", player_actors.size());
    }
    first_call = false;

    if (do_dbg) {
        printf("[SCAN-LOCAL] Scanning %zu actors for local controller\n", player_actors.size());
    }

    int controllers_found = 0;
    int valid_actors = 0;

    for (uint64_t actor : player_actors) {
        if (!is_valid_heap_ptr(actor)) continue;
        valid_actors++;

        // Read Controller from Pawn (actor + 0x3E0)
        uint64_t controller = g_mem.read<uint64_t>(actor + ArcOffsets::Pawn::CONTROLLER);
        if (!is_valid_heap_ptr(controller)) continue;
        controllers_found++;

        // Check bIsLocalPlayerController at offset 0xD94
        // MUST be exactly 1 (true), not just non-zero (could be garbage data)
        uint8_t is_local = g_mem.read<uint8_t>(controller + ArcOffsets::PlayerController::IS_LOCAL_PLAYER_CONTROLLER);

        if (do_dbg && controllers_found <= 5) {
            printf("[SCAN-LOCAL] Actor 0x%lx -> controller 0x%lx -> isLocal=%d\n",
                   actor, controller, is_local);
        }

        // Only accept exactly 1, not any non-zero value (4, 255, etc. are garbage)
        if (is_local == 1) {
            // Found local player!
            // Read pawn from controller to confirm
            uint64_t pawn = g_mem.read<uint64_t>(controller + ArcOffsets::PlayerController::PAWN);

            if (do_dbg) {
                printf("[SCAN-LOCAL] Found local player! actor=0x%lx controller=0x%lx pawn=0x%lx\n",
                       actor, controller, pawn);
            }

            // Try to read camera from CameraManager
            uint64_t cam_mgr = g_mem.read<uint64_t>(controller + ArcOffsets::PlayerController::CAMERA_MANAGER);
            if (is_valid_heap_ptr(cam_mgr)) {
                // CameraManager + 0x3F0 = PCOwner (back reference)
                // CameraManager has ViewTarget at some offset containing POV with Location
                // Try reading camera position from ViewTarget
                // ViewTarget structure: 0x0=Target, 0x10=POV (FMinimalViewInfo with Location at 0x0)
                double cam_loc[3];
                // Try ViewTarget offset (typically around 0x3E0-0x400)
                if (g_mem.read(cam_mgr + 0x3E0 + 0x10, cam_loc, 24)) {  // ViewTarget.POV.Location
                    if (cam_loc[0] != 0 || cam_loc[1] != 0 || cam_loc[2] != 0) {
                        g_camera_pos.x = cam_loc[0];
                        g_camera_pos.y = cam_loc[1];
                        g_camera_pos.z = cam_loc[2];
                        if (do_dbg) {
                            printf("[SCAN-LOCAL] Camera from CameraManager: (%.0f,%.0f,%.0f)\n",
                                   g_camera_pos.x, g_camera_pos.y, g_camera_pos.z);
                        }
                    }
                }
            }

            return is_valid_heap_ptr(pawn) ? pawn : actor;
        }
    }

    if (do_dbg) {
        printf("[SCAN-LOCAL] No local controller found. valid_actors=%d controllers=%d\n",
               valid_actors, controllers_found);
    }
    return 0;
}

FVector2D world_to_screen(const FVector& world) {
    FVector2D result;
    if (!g_view_proj_valid) return result;

    double clip_x = g_view_proj.m[0][0]*world.x + g_view_proj.m[1][0]*world.y + g_view_proj.m[2][0]*world.z + g_view_proj.m[3][0];
    double clip_y = g_view_proj.m[0][1]*world.x + g_view_proj.m[1][1]*world.y + g_view_proj.m[2][1]*world.z + g_view_proj.m[3][1];
    double clip_w = g_view_proj.m[0][3]*world.x + g_view_proj.m[1][3]*world.y + g_view_proj.m[2][3]*world.z + g_view_proj.m[3][3];

    // CRITICAL: clip_w must be POSITIVE (in front of camera)
    // When clip_w is negative, the point is behind the camera and projecting it
    // causes mirrored/phantom markers at inverted screen positions
    if (clip_w <= CLIP_W_EPSILON) return result;

    double rhw = 1.0 / clip_w;
    double ndc_x = clip_x * rhw;
    double ndc_y = clip_y * rhw;

    result.x = (float)((ndc_x + 1.0) * 0.5 * SCREEN_W);
    result.y = (float)((1.0 - ndc_y) * 0.5 * SCREEN_H);
    result.valid = (result.x >= -500 && result.x <= SCREEN_W + 500 &&
                    result.y >= -500 && result.y <= SCREEN_H + 500);

    return result;
}

// =============================================================================
// Bone Decryption (from hunchclient-v3 / forum pg60-61)
// =============================================================================

// Quaternion rotation: rotate vector v by quaternion q (x,y,z,w)
void quat_rotate_vector(const double q[4], const double v[3], double out[3]) {
    double x = q[0], y = q[1], z = q[2], w = q[3];
    double vx = v[0], vy = v[1], vz = v[2];
    double tx = 2.0 * (y * vz - z * vy);
    double ty = 2.0 * (z * vx - x * vz);
    double tz = 2.0 * (x * vy - y * vx);
    out[0] = vx + w * tx + y * tz - z * ty;
    out[1] = vy + w * ty + z * tx - x * tz;
    out[2] = vz + w * tz + x * ty - y * tx;
}

// Software implementation of _mm_shuffle_epi8 for bone decryption
void shuffle_epi8_soft(const uint8_t* data, const uint8_t* mask, uint8_t* out) {
    for (int i = 0; i < 16; i++) {
        uint8_t m = mask[i];
        if (m & 0x80) {
            out[i] = 0;
        } else {
            out[i] = data[m & 0x0F];
        }
    }
}

// 32-bit ROL by 17 on each 32-bit dword within a 64-bit value
uint64_t rot32_by17(uint64_t val) {
    uint64_t result = 0;
    for (int i = 0; i < 2; i++) {
        uint32_t dword = (val >> (i * 32)) & 0xFFFFFFFF;
        uint32_t rotated = ((dword << 17) | (dword >> 15)) & 0xFFFFFFFF;
        result |= (uint64_t)rotated << (i * 32);
    }
    return result;
}

// Decrypt bone array pointer from mesh component
// Returns: bone_array_ptr (0 if failed)
uint64_t decrypt_bone_array(uint64_t mesh) {
    if (!is_valid_heap_ptr(mesh)) return 0;

    // Read encrypted seed (16 bytes) from mesh + 0x7B0
    uint8_t seed_data[16];
    if (!g_mem.read(mesh + BONE_ENCRYPTED_SEED_OFF, seed_data, 16)) {
        return 0;
    }

    // Read shuffle key (16 bytes) from base + 0xA9A4B00
    uint8_t key_data[16];
    if (!g_mem.read(g_base + BONE_SHUFFLE_KEY_RVA, key_data, 16)) {
        return 0;
    }

    // PSHUFB shuffle
    uint8_t shuffled[16];
    shuffle_epi8_soft(seed_data, key_data, shuffled);

    // Extract low 64 bits
    uint64_t shuffled_lo;
    memcpy(&shuffled_lo, shuffled, 8);

    // 32-bit ROL by 17
    uint64_t rotated = rot32_by17(shuffled_lo);

    // XOR with constant
    uint64_t decrypted = rotated ^ BONE_XOR_CONSTANT;

    // Read bone read index from mesh + 0x7FC
    int32_t read_index = g_mem.read<int32_t>(mesh + BONE_READ_INDEX_OFF);

    // Calculate result pointer: decrypted + 16 * read_index + 0x98
    uint64_t result_ptr = decrypted + (16 * read_index) + 0x98;

    // Read bone array pointer
    uint64_t bone_array = g_mem.read<uint64_t>(result_ptr);
    if (!is_valid_heap_ptr(bone_array)) {
        // Try alternative offset (0x88 relative = result_ptr - 0x10)
        bone_array = g_mem.read<uint64_t>(result_ptr - 0x10);
    }

    return is_valid_heap_ptr(bone_array) ? bone_array : 0;
}

// Read bones for an actor and project to screen
// mesh: USkeletalMeshComponent pointer
// Returns map of bone_index -> BonePos
std::unordered_map<int, BonePos> read_actor_bones(uint64_t mesh) {
    std::unordered_map<int, BonePos> result;

    if (!is_valid_heap_ptr(mesh) || !g_view_proj_valid) {
        return result;
    }

    // Decrypt bone array
    uint64_t bone_array = decrypt_bone_array(mesh);
    if (!bone_array) {
        return result;
    }

    // Read ComponentToWorld transform (64 bytes: 4 doubles rot + 3 doubles trans + padding)
    uint8_t c2w_data[64];
    if (!g_mem.read(mesh + COMPONENT_TO_WORLD_OFF, c2w_data, 64)) {
        return result;
    }

    double c2w_rot[4];  // Quaternion (x,y,z,w)
    double c2w_trans[3]; // Translation
    memcpy(c2w_rot, c2w_data, 32);
    memcpy(c2w_trans, c2w_data + 32, 24);

    // Read bone transforms - each bone is 96 bytes (4 doubles rot + 3 doubles trans + padding)
    // We need to read up to MAX_BONE_INDEX bones
    constexpr size_t BONE_TRANSFORM_SIZE = 96;
    constexpr size_t BONE_DATA_SIZE = MAX_BONE_INDEX * BONE_TRANSFORM_SIZE;
    std::vector<uint8_t> bone_data(BONE_DATA_SIZE);

    if (!g_mem.read(bone_array, bone_data.data(), BONE_DATA_SIZE)) {
        return result;
    }

    // Parse and transform bones we care about
    for (int i = 0; i < NUM_BONES_TO_READ; i++) {
        int bone_idx = BONES_TO_READ[i];
        if (bone_idx >= MAX_BONE_INDEX) continue;

        size_t offset = bone_idx * BONE_TRANSFORM_SIZE;

        // Read bone transform (component space)
        double bone_rot[4];
        double bone_trans[3];
        memcpy(bone_rot, bone_data.data() + offset, 32);
        memcpy(bone_trans, bone_data.data() + offset + 32, 24);

        // Transform to world space: rotate by ComponentToWorld quaternion, then add translation
        double world_trans[3];
        quat_rotate_vector(c2w_rot, bone_trans, world_trans);

        double world_x = world_trans[0] + c2w_trans[0];
        double world_y = world_trans[1] + c2w_trans[1];
        double world_z = world_trans[2] + c2w_trans[2];

        // Project to screen
        FVector world_pos = {world_x, world_y, world_z};
        FVector2D screen = world_to_screen(world_pos);

        if (screen.valid) {
            BonePos bp;
            bp.sx = screen.x;
            bp.sy = screen.y;
            bp.wx = world_x;
            bp.wy = world_y;
            bp.wz = world_z;
            bp.valid = true;
            result[bone_idx] = bp;
        }
    }

    return result;
}

// =============================================================================
// Process Finding
// =============================================================================

pid_t find_game_pid() {
    DIR* proc = opendir("/proc");
    if (!proc) return 0;

    pid_t result = 0;
    struct dirent* entry;

    while ((entry = readdir(proc)) != nullptr) {
        if (entry->d_type != DT_DIR) continue;

        pid_t pid = atoi(entry->d_name);
        if (pid <= 0) continue;

        char path[256];
        snprintf(path, sizeof(path), "/proc/%d/comm", pid);

        FILE* f = fopen(path, "r");
        if (!f) continue;

        char comm[256] = {};
        fgets(comm, sizeof(comm), f);
        fclose(f);

        char* nl = strchr(comm, '\n');
        if (nl) *nl = '\0';

        if (strstr(comm, "ARC-WinGDK-Ship") || strstr(comm, "ARC-Win64-Ship") || strcmp(comm, "GameThread") == 0) {
            result = pid;
            break;
        }
    }

    closedir(proc);
    return result;
}

// Validate that PID is still the expected game process (mitigates TOCTOU race)
bool validate_game_pid(pid_t pid) {
    if (pid <= 0) return false;

    char path[256];
    snprintf(path, sizeof(path), "/proc/%d/comm", pid);

    FILE* f = fopen(path, "r");
    if (!f) return false;

    char comm[256] = {};
    fgets(comm, sizeof(comm), f);
    fclose(f);

    char* nl = strchr(comm, '\n');
    if (nl) *nl = '\0';

    return (strstr(comm, "ARC-WinGDK-Ship") || strstr(comm, "ARC-Win64-Ship") || strcmp(comm, "GameThread") == 0);
}

// =============================================================================
// Actor Types and Info
// =============================================================================

enum class ActorType { Unknown, Player, Bot, Loot, Container };

// =============================================================================
// VTable Fingerprinting System
// =============================================================================
// Identifies actor types by vtable characteristics at runtime, rather than
// hardcoded CDO values that break between game updates.

struct VTableFingerprint {
    uint64_t vtable_rva;
    ActorType type;
    int seen_count;
    bool has_mesh;          // Has valid SkeletalMeshComponent at 0x428
    bool has_health;        // Has valid HealthComponent at 0xD20
    bool near_camera;       // Was found near camera (likely player)
};

class VTableClassifier {
public:
    // Check if we've completed discovery
    bool is_ready() const { return discovery_complete_; }

    // Get actor type by vtable (returns Unknown if not yet classified)
    ActorType classify(uint64_t vtable_rva) {
        auto it = vtable_map_.find(vtable_rva);
        if (it != vtable_map_.end()) {
            return it->second.type;
        }
        return ActorType::Unknown;
    }

    // Record an actor during discovery phase
    void record_actor(uint64_t /*actor*/, uint64_t vtable, float dist_to_camera,
                      bool has_mesh, bool has_health, const MemReader& /*mem*/) {
        if (discovery_complete_) return;

        uint64_t vtable_rva = vtable - 0x140000000;  // Convert to RVA

        auto& fp = vtable_map_[vtable_rva];
        fp.vtable_rva = vtable_rva;
        fp.seen_count++;

        if (has_mesh) fp.has_mesh = true;
        if (has_health) fp.has_health = true;
        if (dist_to_camera < LOCAL_PLAYER_DIST_THRESHOLD) fp.near_camera = true;

        discovery_frames_++;
    }

    // Finalize discovery and assign types
    void finalize_discovery() {
        if (discovery_complete_) return;
        if (vtable_map_.empty()) return;

        printf("[VTABLE] Finalizing discovery with %zu unique vtables:\n", vtable_map_.size());

        // Find player vtable: near camera + has mesh
        uint64_t player_vtable = 0;
        int player_score = -1;

        for (auto& [rva, fp] : vtable_map_) {
            int score = 0;
            if (fp.near_camera) score += 100;
            if (fp.has_mesh) score += 50;
            if (fp.has_health) score += 25;

            printf("  RVA 0x%lX: count=%d mesh=%d health=%d near_cam=%d score=%d\n",
                   rva, fp.seen_count, fp.has_mesh, fp.has_health, fp.near_camera, score);

            if (score > player_score) {
                player_score = score;
                player_vtable = rva;
            }
        }

        // Check if ANY vtable has near_camera (proper detection worked)
        bool has_near_camera = false;
        for (auto& [rva, fp] : vtable_map_) {
            if (fp.near_camera) {
                has_near_camera = true;
                break;
            }
        }

        // Fallback: if no near_camera vtables, treat ALL mesh+health vtables as PLAYER
        // This happens when local player/camera detection fails during discovery
        if (!has_near_camera) {
            printf("[VTABLE] WARNING: No near_camera vtables found - treating ALL mesh+health as PLAYER\n");
            for (auto& [rva, fp] : vtable_map_) {
                if (fp.has_mesh && fp.has_health) {
                    fp.near_camera = true;  // Force all potential player vtables
                }
            }
        }

        // Assign types
        // PLAYER requires BOTH near_camera AND has_health (distinguishes from loot/containers)
        for (auto& [rva, fp] : vtable_map_) {
            if (fp.near_camera && fp.has_health) {
                // Near camera AND has health = player (local, teammate, or enemy player)
                fp.type = ActorType::Player;
                printf("[VTABLE] -> 0x%lX = PLAYER (near camera + has health)\n", rva);
            } else if (fp.has_mesh && fp.has_health) {
                // Has mesh and health but not near camera = bot/NPC
                fp.type = ActorType::Bot;
                printf("[VTABLE] -> 0x%lX = BOT (mesh+health, not near camera)\n", rva);
            } else if (fp.has_mesh) {
                // Has mesh but no health = loot/container
                fp.type = ActorType::Loot;
                printf("[VTABLE] -> 0x%lX = LOOT (has mesh, no health)\n", rva);
            } else {
                fp.type = ActorType::Unknown;
                printf("[VTABLE] -> 0x%lX = UNKNOWN\n", rva);
            }
        }

        discovery_complete_ = true;
        printf("[VTABLE] Discovery complete. Player vtable: 0x%lX\n", player_vtable);
    }

    // Reset for new session
    void reset() {
        vtable_map_.clear();
        discovery_complete_ = false;
        discovery_frames_ = 0;
    }

    // Get discovery progress
    int frames_collected() const { return discovery_frames_; }

    // Manual override: set player vtable directly (e.g., from proximity detection)
    void set_player_vtable(uint64_t vtable_rva) {
        auto& fp = vtable_map_[vtable_rva];
        fp.vtable_rva = vtable_rva;
        fp.type = ActorType::Player;
        fp.near_camera = true;
        printf("[VTABLE] Manually set player vtable: 0x%lX\n", vtable_rva);
    }

    // Get all known vtables for debugging
    const std::unordered_map<uint64_t, VTableFingerprint>& get_map() const {
        return vtable_map_;
    }

private:
    std::unordered_map<uint64_t, VTableFingerprint> vtable_map_;
    bool discovery_complete_ = false;
    int discovery_frames_ = 0;
};

static VTableClassifier g_vtable_classifier;

// Check if actor has valid mesh component
bool actor_has_mesh(uint64_t actor) {
    uint64_t mesh = g_mem.read<uint64_t>(actor + 0x428);  // Pawn::MESH
    return is_valid_heap_ptr(mesh);
}

// Check if actor has valid health component
bool actor_has_health(uint64_t actor) {
    uint64_t health = g_mem.read<uint64_t>(actor + 0xD20);  // Pawn::HEALTH_COMPONENT
    return is_valid_heap_ptr(health);
}

struct ActorInfo {
    uint64_t addr;
    ActorType type;
    FVector location;
    float distance;
    FVector2D screen_pos;
    bool is_visible = false;
    std::string player_name;
    uint8_t team_id = 255;      // 255 = unknown, used for friend/foe differentiation
    // Health values (for health bar rendering) - all doubles per Jan 23 forum
    double health = 0.0;
    double max_health = 0.0;
    double armor = 0.0;
    // Bone data for skeleton rendering (key = bone index)
    std::unordered_map<int, BonePos> bones;
};

// =============================================================================
// Player Name Cache
// =============================================================================

struct CachedName {
    std::string name;
    std::chrono::steady_clock::time_point last_update;
};

std::unordered_map<uint64_t, CachedName> g_name_cache;
constexpr int NAME_CACHE_SECONDS = 5;   // Re-read names every 5 seconds
constexpr int NAME_CACHE_EXPIRE = 30;   // Remove from cache after 30 seconds unseen

void cleanup_name_cache() {
    auto now = std::chrono::steady_clock::now();
    for (auto it = g_name_cache.begin(); it != g_name_cache.end(); ) {
        auto elapsed = std::chrono::duration_cast<std::chrono::seconds>(now - it->second.last_update);
        if (elapsed.count() > NAME_CACHE_EXPIRE) {
            it = g_name_cache.erase(it);
        } else {
            ++it;
        }
    }
}

// =============================================================================
// Temporal Smoothing Cache (anti-flicker)
// =============================================================================
// Keeps actors visible for a few frames after they disappear to prevent
// visual flickering caused by borderline distance/visibility checks

// Forward declarations for temporal smoothing
FVector read_actor_location(uint64_t actor);
FVector2D world_to_screen(const FVector& world);

struct CachedActor {
    ActorInfo info;
    int frames_since_seen;  // 0 = seen this frame, >0 = stale
};

std::unordered_map<uint64_t, CachedActor> g_actor_cache;
static int g_frame_counter = 0;

void apply_temporal_smoothing(std::vector<ActorInfo>& actors) {
    g_frame_counter++;

    // Detect sudden drops - if current count is much lower than expected, extend smoothing
    static size_t expected_count = 0;
    bool sudden_drop = (expected_count > 10 && actors.size() < expected_count / 3);
    int effective_smoothing = sudden_drop ?
        g_config.temporal_smoothing_frames * 3 :  // Triple smoothing on sudden drops
        g_config.temporal_smoothing_frames;

    // Mark all cached actors as stale
    for (auto& [addr, cached] : g_actor_cache) {
        cached.frames_since_seen++;
    }

    // Update cache with current frame's actors
    for (const auto& actor : actors) {
        auto it = g_actor_cache.find(actor.addr);
        if (it != g_actor_cache.end()) {
            // Update existing entry
            it->second.info = actor;
            it->second.frames_since_seen = 0;
        } else {
            // New actor
            g_actor_cache[actor.addr] = {actor, 0};
        }
    }

    // Build set of current actor addresses for quick lookup
    std::unordered_set<uint64_t> current_addrs;
    for (const auto& actor : actors) {
        current_addrs.insert(actor.addr);
    }

    // Add recently-seen actors that are missing from current frame
    // Re-read their positions to keep them updated even when temporarily filtered
    int smoothed_count = 0;
    int position_updated = 0;
    for (auto& [addr, cached] : g_actor_cache) {
        if (cached.frames_since_seen > 0 &&
            cached.frames_since_seen <= effective_smoothing &&
            current_addrs.find(addr) == current_addrs.end()) {
            // Actor was seen recently but not in current frame
            // Try to re-read its position to keep it updated
            FVector new_loc = read_actor_location(addr);
            if (new_loc.x != 0 || new_loc.y != 0 || new_loc.z != 0) {
                // Valid position - update the cached info
                cached.info.location = new_loc;
                cached.info.screen_pos = world_to_screen(new_loc);
                position_updated++;
            }
            // Add it back with (possibly updated) position
            actors.push_back(cached.info);
            smoothed_count++;
        }
    }

    // Update expected count (moving average to smooth spikes)
    if (actors.size() > expected_count) {
        expected_count = actors.size();
    } else {
        // Slowly decay expected count
        expected_count = (expected_count * 59 + actors.size()) / 60;
    }

    // Cleanup: remove actors not seen for too long
    int cleanup_threshold = effective_smoothing * 2;
    for (auto it = g_actor_cache.begin(); it != g_actor_cache.end(); ) {
        if (it->second.frames_since_seen > cleanup_threshold) {
            it = g_actor_cache.erase(it);
        } else {
            ++it;
        }
    }

    // Debug output periodically
    static int smooth_log = 0;
    if (g_debug_mode && ++smooth_log % 300 == 0 && smoothed_count > 0) {
        printf("[SMOOTH] Added %d stale actors (%d pos updated, cache=%zu, expected=%zu)\n",
               smoothed_count, position_updated, g_actor_cache.size(), expected_count);
    }
}

// =============================================================================
// Player Name Reading (with decryption)
// =============================================================================

void decode_player_name(uint16_t* buf, int max_len) {
    if (!buf || max_len <= 0) return;

    uint32_t v11 = 0;
    for (int i = 0; i < max_len; i++) {
        uint32_t byte_val = buf[i] & 0xFF;
        if (byte_val == 0) break;

        // Jan 22, 2026: Updated from forum pg60 post #1182 (Netinho466)
        // FNV-1a variant with subtraction constant -187400261 and ROL by 27
        uint32_t inner_term = 16777619u * v11 - 187400261u;
        uint32_t rotated = rol32(inner_term, 27);
        v11 = 16777619u * (v11 + rotated);

        uint32_t xor_mask = v11 & 0x1F;
        uint32_t v13 = byte_val ^ xor_mask;

        // All comparisons must be unsigned (like Python's & 0xFFFFFFFF)
        int32_t v14 = 0;
        if ((uint32_t)(v13 - 80) < 0x2Fu) v14 = -47;
        if ((uint32_t)(v13 - 33) < 0x2Fu) v14 = 47;

        uint32_t v15 = (uint32_t)(v13 + v14 - 48);
        uint32_t v16 = (uint32_t)(v13 + v14 - 53);
        uint32_t v17 = (uint32_t)(v13 + v14);

        // Python: check_val = 1 if v16 >= 5 else 0; v18 = (5 * check_val) - 5
        // So: v16 >= 5 -> v18 = 0; v16 < 5 -> v18 = -5
        int32_t v18 = (v16 >= 5u) ? 0 : -5;
        if (v15 < 5u) v18 = 5;

        uint32_t v19 = v17 + v18;

        int32_t v20 = 0;
        if ((uint32_t)(v19 - 110) < 0xDu) v20 = -13;
        if ((uint32_t)(v19 - 97) < 0xDu) v20 = 13;

        uint32_t v21 = v19 + v20;

        int32_t v22 = 0;
        if ((uint32_t)(v21 - 78) < 0xDu) v22 = -13;
        if ((uint32_t)(v21 - 65) < 0xDu) v22 = 13;

        int32_t v23 = 0;
        if ((uint32_t)(v21 + v22 - 80) < 0x2Fu) v23 = -47;
        if ((uint32_t)(v21 + v22 - 33) < 0x2Fu) v23 = 47;

        buf[i] = (v21 + v22 + v23) & 0xFF;
    }
}

std::string read_player_name_uncached(uint64_t actor) {
    static thread_local int dbg_count = 0;
    static thread_local int name_diag_count = 0;
    static thread_local int name_success = 0;
    static thread_local int name_fail_direct = 0;
    static thread_local int name_fail_ps = 0;
    static thread_local int name_fail_decrypt = 0;

    bool do_dbg = g_verbose_mode && (dbg_count++ % DEBUG_LOG_INTERVAL_SLOW == 0);

    // Periodic diagnostic (every 300 calls = ~5 seconds at 60fps)
    bool do_diag = (++name_diag_count % 300 == 0);

    // Jan 20: Try direct PlayerName on Actor at 0x438 first
    constexpr int ACTOR_PLAYER_NAME = 0x438;
    uint64_t name_ptr = g_mem.read<uint64_t>(actor + ACTOR_PLAYER_NAME);
    uint32_t name_len = g_mem.read<uint32_t>(actor + ACTOR_PLAYER_NAME + 8);

    if (do_dbg) {
        printf("[NAME DBG] actor=0x%lx direct(0x438) -> name_ptr=0x%lx len=%u valid=%d\n",
               actor, name_ptr, name_len, is_valid_heap_ptr(name_ptr) ? 1 : 0);
    }

    // If direct path fails, try PlayerState path
    if (!is_valid_heap_ptr(name_ptr) || name_len == 0 || name_len > 64) {
        name_fail_direct++;
        uint64_t player_state = g_mem.read<uint64_t>(actor + ArcOffsets::Pawn::PLAYER_STATE);

        if (do_dbg) {
            printf("[NAME DBG] fallback: PLAYER_STATE(0x%x) -> 0x%lx valid=%d\n",
                   ArcOffsets::Pawn::PLAYER_STATE, player_state, is_valid_heap_ptr(player_state) ? 1 : 0);
        }

        if (!is_valid_heap_ptr(player_state)) {
            name_fail_ps++;
            if (do_diag) {
                printf("[NAME DIAG] success=%d fail_direct=%d fail_ps=%d fail_decrypt=%d\n",
                       name_success, name_fail_direct, name_fail_ps, name_fail_decrypt);
            }
            return "";
        }

        // PlayerNamePrivate is an FString at PlayerState + 0x440
        name_ptr = g_mem.read<uint64_t>(player_state + ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE);
        name_len = g_mem.read<uint32_t>(player_state + ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE + 8);

        if (do_dbg) {
            printf("[NAME DBG] fallback: NAME_PRIVATE(0x%x) -> ptr=0x%lx len=%u valid=%d\n",
                   ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE, name_ptr, name_len,
                   is_valid_heap_ptr(name_ptr) ? 1 : 0);
        }
    }

    if (!is_valid_heap_ptr(name_ptr) || name_len == 0 || name_len > 64) {
        if (do_diag) {
            printf("[NAME DIAG] success=%d fail_direct=%d fail_ps=%d fail_decrypt=%d (ptr=0x%lx len=%u)\n",
                   name_success, name_fail_direct, name_fail_ps, name_fail_decrypt, name_ptr, name_len);
        }
        return "";
    }

    // Read the wide string (UTF-16)
    uint16_t wbuf[65] = {};
    if (!g_mem.read(name_ptr, wbuf, name_len * 2)) return "";

    // Save raw values for diagnostic
    uint16_t raw_sample[4] = {wbuf[0], wbuf[1], wbuf[2], wbuf[3]};

    if (do_dbg) {
        printf("[NAME DBG] raw wbuf[0..3]: %04x %04x %04x %04x\n", wbuf[0], wbuf[1], wbuf[2], wbuf[3]);
    }

    // Decrypt the name
    decode_player_name(wbuf, name_len);

    if (do_dbg) {
        printf("[NAME DBG] dec wbuf[0..3]: %04x %04x %04x %04x\n", wbuf[0], wbuf[1], wbuf[2], wbuf[3]);
    }

    // Convert to ASCII, filtering non-printable characters
    std::string result;
    int printable_count = 0;
    int total_count = 0;

    for (uint32_t i = 0; i < name_len && wbuf[i]; i++) {
        total_count++;
        if (wbuf[i] >= 0x20 && wbuf[i] <= 0x7E) {
            // Printable ASCII only (space through tilde)
            result += (char)wbuf[i];
            printable_count++;
        }
        // Skip control characters and high bytes entirely
    }

    if (do_dbg || do_diag) {
        printf("[NAME DBG] result: '%s' (printable: %d/%d) raw_len=%u\n",
               result.c_str(), printable_count, total_count, name_len);
        // Show raw->decrypted for first 4 chars to verify decrypt algorithm
        printf("[NAME DBG] raw->dec: %04x->%04x %04x->%04x %04x->%04x %04x->%04x\n",
               raw_sample[0], wbuf[0],
               raw_sample[1], wbuf[1],
               raw_sample[2], wbuf[2],
               raw_sample[3], wbuf[3]);
        fflush(stdout);
    }

    // If less than 50% of characters are printable, the decrypt is likely broken
    // Return empty string to avoid sending garbage
    if (total_count > 0 && printable_count < total_count / 2) {
        name_fail_decrypt++;
        if (do_diag) {
            printf("[NAME DIAG] DECRYPT FAIL: success=%d fail_direct=%d fail_ps=%d fail_decrypt=%d\n",
                   name_success, name_fail_direct, name_fail_ps, name_fail_decrypt);
        }
        return "";
    }

    // Also reject names that are too short after filtering (likely garbage)
    if (result.length() < 2 && name_len > 3) {
        name_fail_decrypt++;
        return "";
    }

    name_success++;
    return result;
}

std::string read_player_name(uint64_t actor) {
    auto now = std::chrono::steady_clock::now();

    // Check cache
    auto it = g_name_cache.find(actor);
    if (it != g_name_cache.end()) {
        auto elapsed = std::chrono::duration_cast<std::chrono::seconds>(now - it->second.last_update);
        if (elapsed.count() < NAME_CACHE_SECONDS) {
            return it->second.name;
        }
    }

    // Cache miss or expired - read fresh
    std::string name = read_player_name_uncached(actor);

    // Update cache
    g_name_cache[actor] = {name, now};

    return name;
}

// =============================================================================
// Actor Reading
// =============================================================================

// CDO-based identification (original method - most stable)
ActorType identify_actor_by_cdo(uint64_t actor) {
    uint32_t cdo = g_mem.read<uint32_t>(actor + 0xB0);
    uint32_t actor_type_id = cdo & 0xFFFF0000;

    // CDO debug disabled - values are known (enable if needed for debugging)
    // Player=0x010E0000, Bot=0x000A0000, Container=0x00080000, Loot=0x000C0000

    // Player: CDO == 0x010E0000
    if (actor_type_id == ArcOffsets::HunchClient::EACTOR_PLAYER) {
        return ActorType::Player;
    }

    // Bot: CDO == 0x000A0000 (ARC_WASP)
    if (actor_type_id == ArcOffsets::HunchClient::EACTOR_ARC_WASP) {
        return ActorType::Bot;
    }

    // Bot: CDO == 0x010A0000 (TARGET) with flag check
    // Note: Only TARGET actors with flag==1 at offset 0x1D0 are valid bots
    // Other TARGET actors are intentionally filtered as Unknown (boundary markers, etc.)
    if (actor_type_id == ArcOffsets::HunchClient::EACTOR_TARGET) {
        uint64_t flag = g_mem.read<uint64_t>(actor + 0x1D0);
        if (flag == 1) {
            return ActorType::Bot;
        }
        return ActorType::Unknown;
    }

    // Container: CDO == 0x00080000
    if (actor_type_id == ArcOffsets::HunchClient::EACTOR_CHEST) {
        return ActorType::Container;
    }

    // Loot: CDO == 0x000C0000
    if (actor_type_id == ArcOffsets::HunchClient::EACTOR_LOOT) {
        return ActorType::Loot;
    }

    return ActorType::Unknown;
}

FVector read_actor_location(uint64_t actor) {
    // Jan 20, 2026: ROOT_COMPONENT is at 0x228 (verified via vtable scan)
    // Location is stored as FVector3d (doubles) at offset 0x1D0
    uint64_t root = g_mem.read<uint64_t>(actor + ArcOffsets::Actor::ROOT_COMPONENT);

    if (!is_valid_heap_ptr(root)) {
        return {};
    }

    // Read location as doubles (UE5 Large World Coordinates)
    double loc_d[3];
    if (g_mem.read(root + ArcOffsets::SceneComponent::WORLD_LOCATION_DOUBLE, loc_d, sizeof(loc_d))) {
        // Convert to float for FVector
        FVector loc;
        loc.x = static_cast<float>(loc_d[0]);
        loc.y = static_cast<float>(loc_d[1]);
        loc.z = static_cast<float>(loc_d[2]);

        // Debug first few
        static thread_local int loc_debug = 0;
        if (g_verbose_mode && loc_debug < 3 && (loc.x != 0 || loc.y != 0 || loc.z != 0)) {
            printf("[LOC] actor=0x%lx root=0x%lx -> (%.1f, %.1f, %.1f)\n",
                   actor, root, loc.x, loc.y, loc.z);
            loc_debug++;
        }

        return loc;
    }

    return {};
}

// Detected local player actor (found by minimum distance to camera)
static uint64_t g_detected_local_player = 0;

// Debug counters for player tracking
static int g_players_found = 0;
static int g_players_added = 0;
static FVector g_detected_local_pos = {};

// =============================================================================
// VTable → ActorType Cache (avoid repeated CDO reads for same vtable)
// =============================================================================

static std::unordered_map<uint64_t, ActorType> g_vtable_type_cache;
constexpr size_t VTABLE_CACHE_MAX = 1000;  // Limit cache size

static void vtable_cache_insert(uint64_t vtable, ActorType type) {
    if (g_vtable_type_cache.size() >= VTABLE_CACHE_MAX) {
        // Simple eviction: clear when full (could use LRU if needed)
        g_vtable_type_cache.clear();
    }
    g_vtable_type_cache[vtable] = type;
}

// Reset all state for recalibration (called when match ends/changes)
void reset_state_for_recalibration() {
    g_calibration = {};
    g_uworld_ptr = 0;
    g_level_ptr = 0;
    g_view_proj_valid = false;
    g_camera_pos = {};
    g_world_time = 0.0f;
    g_world_time_offset = -1;
    g_local_pawn = 0;
    g_detected_local_player = 0;
    g_detected_local_pos = {};
    g_players_found = 0;
    g_players_added = 0;
    g_name_cache.clear();
    g_vtable_type_cache.clear();
    // Note: g_vtable_classifier.reset() is called separately in main loop
}

// Lightweight actor data - only what we need (16 bytes vs 560 bytes)
struct ActorHeader {
    uint64_t vtable;           // Offset 0x000
    uint64_t root_component;   // Offset 0x228
};

// Actor type identification using vtable fingerprinting
ActorType identify_actor_by_vtable(uint64_t vtable) {
    if (!is_valid_heap_ptr(vtable)) return ActorType::Unknown;
    uint64_t vtable_rva = vtable - g_base;
    return g_vtable_classifier.classify(vtable_rva);
}

std::vector<ActorInfo> read_actors(uint64_t /*uworld*/, uint64_t local_pawn) {
    std::vector<ActorInfo> actors;

    // Get local player position for distance calculation
    // Helper to check if a position is within sane world bounds (not garbage memory)
    auto is_sane_position = [](const FVector& p) -> bool {
        // UE5 world coordinates are typically within +/- 10 million units
        constexpr double MAX_COORD = 10000000.0;
        return std::abs(p.x) < MAX_COORD && std::abs(p.y) < MAX_COORD && std::abs(p.z) < MAX_COORD;
    };

    FVector local_pos = {};
    if (is_valid_heap_ptr(local_pawn)) {
        local_pos = read_actor_location(local_pawn);
    }
    // Fallback to detected local player position (re-read to avoid stale data)
    if (!is_sane_position(local_pos) && is_valid_heap_ptr(g_detected_local_player)) {
        local_pos = read_actor_location(g_detected_local_player);
    }
    // Final fallback to camera position
    if (!is_sane_position(local_pos)) {
        local_pos = g_camera_pos;
    }

    // Debug: print local player info once per second
    static thread_local int local_dbg = 0;
    if (g_debug_mode && local_dbg++ % DEBUG_LOG_INTERVAL == 0) {
        printf("[LOCAL] pawn=0x%lx valid=%d pos=(%.0f,%.0f,%.0f) cam=(%.0f,%.0f,%.0f)\n",
               local_pawn, is_valid_heap_ptr(local_pawn) ? 1 : 0,
               local_pos.x, local_pos.y, local_pos.z,
               g_camera_pos.x, g_camera_pos.y, g_camera_pos.z);
        fflush(stdout);
    }

    uint64_t level = g_level_ptr;
    if (!is_valid_heap_ptr(level)) return actors;

    // Retry logic for transient memory read failures
    // The game may be updating the TArray during our read, causing brief invalid states
    uint64_t actors_data = 0;
    uint32_t actors_count = 0;
    constexpr int MAX_READ_RETRIES = 3;

    for (int retry = 0; retry < MAX_READ_RETRIES; retry++) {
        actors_data = g_mem.read<uint64_t>(level + g_calibration.actors_offset);
        actors_count = g_mem.read<uint32_t>(level + g_calibration.actors_offset + 8);

        if (is_valid_heap_ptr(actors_data) && actors_count > 0 && actors_count <= MAX_ACTORS_VALID) {
            break;  // Valid read
        }

        // Brief pause before retry (100 microseconds)
        if (retry < MAX_READ_RETRIES - 1) {
            std::this_thread::sleep_for(std::chrono::microseconds(100));
        }
    }

    if (!is_valid_heap_ptr(actors_data) || actors_count == 0 || actors_count > MAX_ACTORS_VALID) {
        return actors;
    }

    // Pre-allocate for expected output size (reduces reallocations)
    actors.reserve(std::min<size_t>(actors_count / 4, 200));

    constexpr size_t BATCH_SIZE = 128;
    uint64_t actor_ptrs[BATCH_SIZE];

    // Scatter-gather buffers for efficient batched reads (zero-init for safety)
    ActorHeader headers[BATCH_SIZE] = {};
    double locations[BATCH_SIZE][3] = {};
    uint64_t attach_parents[BATCH_SIZE] = {};
    memreader_sg_entry sg_entries[BATCH_SIZE * 4];  // vtable+root, location, attach_parent

    // Debug: track scatter-gather performance
    static thread_local int sg_debug = 0;
    bool do_sg_debug = g_debug_mode && (sg_debug % DEBUG_LOG_INTERVAL == 0);
    sg_debug++;

    // Diagnostic counters for flickering investigation
    int diag_valid_ptrs = 0, diag_valid_vtable = 0, diag_valid_root = 0;
    int diag_valid_loc = 0, diag_no_attach = 0, diag_typed = 0;

    if (do_sg_debug) {
        printf("[SG-DEBUG] actors_count=%u actors_data=0x%lx\n", actors_count, actors_data);
    }

    for (uint32_t i = 0; i < actors_count; i += BATCH_SIZE) {
        size_t batch = std::min<size_t>(BATCH_SIZE, actors_count - i);

        // Clear arrays for this batch to prevent stale data
        memset(headers, 0, sizeof(headers));
        memset(locations, 0, sizeof(locations));
        memset(attach_parents, 0, sizeof(attach_parents));

        // Phase 1: Batch read actor pointers (single read for whole batch)
        if (!g_mem.read(actors_data + i * 8, actor_ptrs, batch * 8)) continue;

        // Phase 2: Filter valid actors and prepare scatter-gather for headers
        size_t valid_count = 0;
        size_t valid_indices[BATCH_SIZE];

        for (size_t j = 0; j < batch; j++) {
            if (!is_valid_heap_ptr(actor_ptrs[j])) continue;
            if (actor_ptrs[j] == local_pawn) continue;
            valid_indices[valid_count++] = j;
            diag_valid_ptrs++;
        }

        if (valid_count == 0) continue;

        if (do_sg_debug && i == 0) {
            printf("[SG-DEBUG] batch=%zu valid_count=%zu first_actor=0x%lx\n",
                   batch, valid_count, actor_ptrs[valid_indices[0]]);
        }

        // Phase 3: Scatter-gather read vtable and root_component for all valid actors
        // We read vtable (8 bytes at offset 0) and root_component (8 bytes at offset 0x228)
        int sg_count = 0;
        for (size_t k = 0; k < valid_count; k++) {
            uint64_t actor = actor_ptrs[valid_indices[k]];
            // Read vtable
            sg_entries[sg_count].address = actor;
            sg_entries[sg_count].size = 8;
            sg_entries[sg_count].buffer = &headers[k].vtable;
            sg_entries[sg_count].result = 0;
            sg_count++;
            // Read root_component
            sg_entries[sg_count].address = actor + ArcOffsets::Actor::ROOT_COMPONENT;
            sg_entries[sg_count].size = 8;
            sg_entries[sg_count].buffer = &headers[k].root_component;
            sg_entries[sg_count].result = 0;
            sg_count++;
        }

        int sg_result = g_mem.scatter_read(sg_entries, sg_count);

        if (do_sg_debug && i == 0) {
            printf("[SG-DEBUG] Phase3: sg_count=%d sg_result=%d\n", sg_count, sg_result);
            if (valid_count > 0) {
                printf("[SG-DEBUG] headers[0]: vtable=0x%lx root=0x%lx\n",
                       headers[0].vtable, headers[0].root_component);
            }
        }

        // Phase 4: Scatter-gather read locations and attach_parents from root components
        sg_count = 0;
        for (size_t k = 0; k < valid_count; k++) {
            if (!is_valid_heap_ptr(headers[k].root_component)) {
                locations[k][0] = locations[k][1] = locations[k][2] = 0;
                attach_parents[k] = 0;
                continue;
            }
            // Read location (24 bytes)
            sg_entries[sg_count].address = headers[k].root_component + ArcOffsets::SceneComponent::WORLD_LOCATION_DOUBLE;
            sg_entries[sg_count].size = 24;
            sg_entries[sg_count].buffer = locations[k];
            sg_entries[sg_count].result = 0;
            sg_count++;
            // Read attach_parent (8 bytes)
            sg_entries[sg_count].address = headers[k].root_component + ArcOffsets::SceneComponent::ATTACH_PARENT;
            sg_entries[sg_count].size = 8;
            sg_entries[sg_count].buffer = &attach_parents[k];
            sg_entries[sg_count].result = 0;
            sg_count++;
        }

        if (sg_count > 0) {
            g_mem.scatter_read(sg_entries, sg_count);
        }

        // Phase 5: Process actors with prefetched data
        for (size_t k = 0; k < valid_count; k++) {
            uint64_t actor = actor_ptrs[valid_indices[k]];
            const ActorHeader& hdr = headers[k];

            // Skip if scatter_read failed (vtable would be 0)
            if (!is_valid_heap_ptr(hdr.vtable)) continue;
            diag_valid_vtable++;

            // Check root_component validity
            if (is_valid_heap_ptr(hdr.root_component)) diag_valid_root++;

            // Skip actors that are attached to another actor (child actors, equipment, etc.)
            // These have an AttachParent and would appear as phantom duplicates
            static thread_local int attach_skip_count = 0;
            static thread_local int attach_log = 0;
            if (is_valid_heap_ptr(attach_parents[k])) {
                attach_skip_count++;
                continue;
            }
            diag_no_attach++;
            if (g_verbose_mode && ++attach_log % DEBUG_LOG_INTERVAL == 0 && attach_skip_count > 0) {
                printf("[ATTACH] Skipped %d actors with AttachParent\n", attach_skip_count);
                attach_skip_count = 0;
            }

            // Early distance filter BEFORE type identification
            FVector loc = {locations[k][0], locations[k][1], locations[k][2]};
            float dist = (float)(loc - local_pos).length() / 100.0f;

            // Skip obviously invalid locations
            if (loc.x == 0 && loc.y == 0 && loc.z == 0) continue;
            diag_valid_loc++;

            // Calculate distance to camera for vtable discovery
            float cam_dist = (float)(loc - g_camera_pos).length() / 100.0f;

            // VTable fingerprinting: during discovery, record actor characteristics
            if (!g_vtable_classifier.is_ready()) {
                bool has_mesh = actor_has_mesh(actor);
                bool has_health = actor_has_health(actor);
                g_vtable_classifier.record_actor(actor, hdr.vtable, cam_dist,
                                                  has_mesh, has_health, g_mem);
            }

            // Identify type: check vtable cache first, then CDO, then vtable fingerprinting
            ActorType type = ActorType::Unknown;
            auto cache_it = g_vtable_type_cache.find(hdr.vtable);
            if (cache_it != g_vtable_type_cache.end()) {
                // Cache hit - use cached type
                type = cache_it->second;
            } else {
                // Cache miss - identify by CDO and cache result
                type = identify_actor_by_cdo(actor);
                if (type != ActorType::Unknown) {
                    vtable_cache_insert(hdr.vtable, type);
                }
            }

            // Debug: track what happens to players
            bool is_player = (type == ActorType::Player);
            if (is_player) {
                g_players_found++;
                // Debug first few players each second
                static thread_local int dbg_frame = 0;
                if (g_verbose_mode && dbg_frame++ % DEBUG_LOG_INTERVAL == 0 && g_players_found <= 5) {
                    printf("[PLAYER-DBG] Found player at (%.0f,%.0f,%.0f) dist=%.1fm cam_dist=%.1fm\n",
                           loc.x, loc.y, loc.z, dist, cam_dist);
                }
            }

            // If CDO didn't match, try vtable fingerprinting
            if (type == ActorType::Unknown) {
                type = identify_actor_by_vtable(hdr.vtable);

                // Cache the vtable fingerprint result too
                if (type != ActorType::Unknown) {
                    vtable_cache_insert(hdr.vtable, type);
                }

                // During discovery, if classifier not ready, treat actors near camera as potential players
                if (!g_vtable_classifier.is_ready() && cam_dist < LOCAL_PLAYER_DIST_THRESHOLD) {
                    uint64_t vtable_rva = hdr.vtable - g_base;
                    g_vtable_classifier.set_player_vtable(vtable_rva);
                    type = ActorType::Player;
                    vtable_cache_insert(hdr.vtable, type);
                }
            }

            // Skip unknown actors (but count them for stats)
            if (type == ActorType::Unknown) continue;

            // Apply distance filter only when we have a sane reference position
            // Skip filtering if local_pos is at origin (failed to get valid position)
            bool has_valid_ref = is_sane_position(local_pos) && (local_pos.x != 0 || local_pos.y != 0 || local_pos.z != 0);
            if (has_valid_ref && (dist > g_config.max_distance || dist < 1.0f)) continue;

            if (type == ActorType::Bot && !g_config.show_bots) continue;
            if (type == ActorType::Player && !g_config.show_players) continue;
            if (type == ActorType::Loot && !g_config.show_loot) continue;
            if (type == ActorType::Container && !g_config.show_containers) continue;

            ActorInfo info = {};
            info.addr = actor;
            info.type = type;
            info.location = loc;
            info.distance = dist;
            info.screen_pos = world_to_screen(loc);
            info.is_visible = check_actor_visible(actor);

            // Read team ID and health for players and bots
            if (type == ActorType::Player || type == ActorType::Bot) {
                info.team_id = g_mem.read<uint8_t>(actor + ArcOffsets::Actor::TEAM_ID);

                // Read health values (all doubles per Jan 23 forum)
                uint64_t health_comp = g_mem.read<uint64_t>(actor + ArcOffsets::Pawn::HEALTH_COMPONENT);
                if (is_valid_heap_ptr(health_comp)) {
                    info.health = g_mem.read<double>(health_comp + ArcOffsets::HealthComponent::CACHED_HEALTH);
                    info.max_health = g_mem.read<double>(health_comp + ArcOffsets::HealthComponent::MAX_HEALTH);
                    info.armor = g_mem.read<double>(health_comp + ArcOffsets::HealthComponent::ARMOR);

                    if (g_debug_mode && info.max_health > 0.0) {
                        static int health_log_counter = 0;
                        if (++health_log_counter % 300 == 1) {  // Log every ~5 sec
                            printf("[HEALTH] actor=0x%lx comp=0x%lx hp=%.0f/%.0f armor=%.0f\n",
                                   actor, health_comp, info.health, info.max_health, info.armor);
                        }
                    }
                } else if (g_verbose_mode) {
                    static int invalid_comp_counter = 0;
                    if (++invalid_comp_counter % 300 == 1) {
                        printf("[HEALTH] Invalid health_comp=0x%lx for actor=0x%lx\n", health_comp, actor);
                    }
                }

                // Read bones for skeleton rendering (only for nearby actors to save CPU)
                if (dist < 150.0f) {
                    uint64_t mesh = g_mem.read<uint64_t>(actor + ArcOffsets::Pawn::MESH);
                    if (is_valid_heap_ptr(mesh)) {
                        info.bones = read_actor_bones(mesh);

                        // Debug: log bone count periodically
                        static int bone_log_counter = 0;
                        if (g_debug_mode && ++bone_log_counter % 300 == 1 && !info.bones.empty()) {
                            printf("[BONES] actor=0x%lx mesh=0x%lx bones=%zu (head=%s)\n",
                                   actor, mesh, info.bones.size(),
                                   info.bones.count(BONE_HEAD) ? "yes" : "no");
                        }
                    }
                }
            }

            // Read player name for close players only
            if (type == ActorType::Player && dist < 200.0f) {
                info.player_name = read_player_name(actor);
            }

            // Track players being added
            if (is_player) {
                g_players_added++;
            }

            diag_typed++;
            actors.push_back(info);
        }
    }

    // Diagnostic output for pipeline debugging
    static thread_local int diag_frame = 0;
    static thread_local size_t last_actor_count = 0;
    diag_frame++;

    // ALWAYS log when actor count drops significantly (flickering detection)
    bool significant_drop = (last_actor_count > 5 && actors.size() < last_actor_count / 2);
    if (significant_drop) {
        printf("[FLICKER] Actor count dropped: %zu -> %zu (ptrs=%d vtable=%d loc=%d typed=%d)\n",
               last_actor_count, actors.size(), diag_valid_ptrs, diag_valid_vtable,
               diag_valid_loc, diag_typed);
        printf("[FLICKER] local_pos=(%.0f,%.0f,%.0f) cam_pos=(%.0f,%.0f,%.0f)\n",
               local_pos.x, local_pos.y, local_pos.z,
               g_camera_pos.x, g_camera_pos.y, g_camera_pos.z);
    }
    last_actor_count = actors.size();

    if (g_debug_mode && diag_frame % DEBUG_LOG_INTERVAL == 0) {
        printf("[DIAG] ptrs=%d vtable=%d root=%d noAttach=%d loc=%d typed=%d final=%zu\n",
               diag_valid_ptrs, diag_valid_vtable, diag_valid_root,
               diag_no_attach, diag_valid_loc, diag_typed, actors.size());
    }

    // Report player tracking stats
    static thread_local int report_frame = 0;
    if (++report_frame % DEBUG_LOG_INTERVAL == 0) {
        if (g_debug_mode) {
            int players_in_list = 0;
            for (const auto& a : actors) {
                if (a.type == ActorType::Player) players_in_list++;
            }
            printf("[PLAYER-STAT] Found=%d Added=%d InList=%d (before local removal)\n",
                   g_players_found, g_players_added, players_in_list);
        }
        g_players_found = 0;
        g_players_added = 0;
    }

    // After processing actors, check if we should finalize discovery
    static thread_local int discovery_frames = 0;
    if (!g_vtable_classifier.is_ready()) {
        discovery_frames++;
        if (discovery_frames > DISCOVERY_FRAME_COUNT) {
            g_vtable_classifier.finalize_discovery();
        }
    }

    // Detect local player: find the closest player-type actor to the camera
    // This is a fallback when GameInstance decryption doesn't work
    if (!is_valid_heap_ptr(local_pawn)) {
        float min_dist = LOCAL_PLAYER_DIST_THRESHOLD;
        uint64_t closest_player = 0;
        FVector closest_pos = {};
        size_t closest_idx = (size_t)-1;

        for (size_t i = 0; i < actors.size(); i++) {
            if (actors[i].type == ActorType::Player) {
                // Calculate distance to camera
                float cam_dist = (float)(actors[i].location - g_camera_pos).length() / 100.0f;
                if (cam_dist < min_dist) {
                    min_dist = cam_dist;
                    closest_player = actors[i].addr;
                    closest_pos = actors[i].location;
                    closest_idx = i;
                }
            }
        }

        if (closest_idx != (size_t)-1) {
            // Found local player - remove from actors list and update globals
            g_detected_local_player = closest_player;
            g_detected_local_pos = closest_pos;

            static thread_local int detect_dbg = 0;
            if (g_debug_mode && detect_dbg++ % DEBUG_LOG_INTERVAL == 0) {
                printf("[DETECT] Local player: 0x%lx at (%.0f,%.0f,%.0f) dist=%.1fm\n",
                       closest_player, closest_pos.x, closest_pos.y, closest_pos.z, min_dist);
            }

            // Remove from actors list
            actors.erase(actors.begin() + closest_idx);

            // Recalculate distances using detected local player position
            for (auto& a : actors) {
                a.distance = (float)(a.location - g_detected_local_pos).length() / 100.0f;
            }
        }
    }

    // Deduplicate actors at nearly identical positions (e.g., pawn + attached mesh)
    // Two passes: world-space dedup, then screen-space dedup
    {
        constexpr float DEDUP_THRESHOLD_WORLD = 500.0f;  // ~5m in world space
        constexpr float DEDUP_THRESHOLD_SCREEN = 50.0f;  // 50 pixels on screen

        auto priority = [](const ActorInfo& a) -> int {
            int p = 0;
            if (a.type == ActorType::Player) p += 100;
            else if (a.type == ActorType::Bot) p += 50;
            if (a.screen_pos.valid) p += 10;
            return p;
        };

        size_t initial_count = actors.size();

        // Pass 1: World-space deduplication
        std::sort(actors.begin(), actors.end(), [](const ActorInfo& a, const ActorInfo& b) {
            if (std::abs(a.location.x - b.location.x) > 1.0f)
                return a.location.x < b.location.x;
            return a.location.y < b.location.y;
        });

        std::vector<bool> keep(actors.size(), true);
        for (size_t i = 0; i < actors.size(); i++) {
            if (!keep[i]) continue;
            for (size_t j = i + 1; j < actors.size(); j++) {
                if (!keep[j]) continue;
                if (actors[j].location.x - actors[i].location.x > DEDUP_THRESHOLD_WORLD)
                    break;

                float dx = actors[i].location.x - actors[j].location.x;
                float dy = actors[i].location.y - actors[j].location.y;
                if (std::sqrt(dx*dx + dy*dy) < DEDUP_THRESHOLD_WORLD) {
                    if (priority(actors[j]) > priority(actors[i])) {
                        keep[i] = false;
                        break;
                    } else {
                        keep[j] = false;
                    }
                }
            }
        }

        std::vector<ActorInfo> pass1;
        pass1.reserve(actors.size());
        for (size_t i = 0; i < actors.size(); i++) {
            if (keep[i]) pass1.push_back(std::move(actors[i]));
        }

        // Pass 2: Screen-space deduplication (for actors that are close on screen)
        std::sort(pass1.begin(), pass1.end(), [](const ActorInfo& a, const ActorInfo& b) {
            return a.screen_pos.x < b.screen_pos.x;
        });

        keep.assign(pass1.size(), true);
        for (size_t i = 0; i < pass1.size(); i++) {
            if (!keep[i] || !pass1[i].screen_pos.valid) continue;
            for (size_t j = i + 1; j < pass1.size(); j++) {
                if (!keep[j] || !pass1[j].screen_pos.valid) continue;
                if (pass1[j].screen_pos.x - pass1[i].screen_pos.x > DEDUP_THRESHOLD_SCREEN)
                    break;

                float sdx = pass1[i].screen_pos.x - pass1[j].screen_pos.x;
                float sdy = pass1[i].screen_pos.y - pass1[j].screen_pos.y;
                if (std::sqrt(sdx*sdx + sdy*sdy) < DEDUP_THRESHOLD_SCREEN) {
                    if (priority(pass1[j]) > priority(pass1[i])) {
                        keep[i] = false;
                        break;
                    } else {
                        keep[j] = false;
                    }
                }
            }
        }

        actors.clear();
        actors.reserve(pass1.size());
        for (size_t i = 0; i < pass1.size(); i++) {
            if (keep[i]) actors.push_back(std::move(pass1[i]));
        }

        static thread_local int dedup_log = 0;
        if (g_debug_mode && ++dedup_log % DEBUG_LOG_INTERVAL == 0 && actors.size() < initial_count) {
            printf("[DEDUP] Removed %zu duplicate actors (world+screen)\n", initial_count - actors.size());
        }
    }

    // Diagnostic: Detect mirrored actors (position inversion)
    // Check for actors at similar distances from camera but in opposite directions
    {
        static thread_local int mirror_log = 0;
        if (g_verbose_mode && ++mirror_log % DEBUG_LOG_INTERVAL == 0) {
            int mirror_count = 0;
            // Check for actors at similar distances but opposite directions
            for (size_t i = 0; i < actors.size() && mirror_count < 3; i++) {
                if (actors[i].type != ActorType::Player && actors[i].type != ActorType::Bot) continue;
                FVector rel_i = actors[i].location - g_camera_pos;
                float dist_i = std::sqrt(rel_i.x*rel_i.x + rel_i.y*rel_i.y);
                if (dist_i < 10000) continue;  // Only check actors > 100m away

                for (size_t j = i + 1; j < actors.size(); j++) {
                    if (actors[j].type != ActorType::Player && actors[j].type != ActorType::Bot) continue;
                    FVector rel_j = actors[j].location - g_camera_pos;
                    float dist_j = std::sqrt(rel_j.x*rel_j.x + rel_j.y*rel_j.y);

                    // Check if distances are similar (within 10%)
                    if (std::abs(dist_i - dist_j) > dist_i * 0.1f) continue;

                    // Check if directions are opposite (dot product negative)
                    float dot = rel_i.x * rel_j.x + rel_i.y * rel_j.y;
                    float cos_angle = dot / (dist_i * dist_j);

                    if (cos_angle < -0.8f) {  // Roughly opposite directions (angle > 144°)
                        printf("[MIRROR] Opposite direction pair found:\n");
                        printf("[MIRROR]   Actor %zu: world(%.0f,%.0f,%.0f) dist=%.0fm type=%d\n",
                               i, actors[i].location.x, actors[i].location.y, actors[i].location.z,
                               actors[i].distance, (int)actors[i].type);
                        printf("[MIRROR]   Actor %zu: world(%.0f,%.0f,%.0f) dist=%.0fm type=%d\n",
                               j, actors[j].location.x, actors[j].location.y, actors[j].location.z,
                               actors[j].distance, (int)actors[j].type);
                        printf("[MIRROR]   cos_angle=%.2f (opposite if < -0.8)\n", cos_angle);
                        mirror_count++;
                        break;
                    }
                }
            }
            if (mirror_count > 0) {
                printf("[MIRROR] Found %d opposite-direction pairs!\n", mirror_count);
            }
        }
    }

    // Sort by distance for proper rendering order
    std::sort(actors.begin(), actors.end(), [](const ActorInfo& a, const ActorInfo& b) {
        return a.distance > b.distance;  // Far to near
    });

    return actors;
}

// =============================================================================
// JSON Output
// =============================================================================

// Escape a string for JSON (handle control chars, quotes, backslashes, and sanitize invalid bytes)
std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 10);

    for (size_t i = 0; i < s.size(); i++) {
        unsigned char c = static_cast<unsigned char>(s[i]);

        if (c == '"') out += "\\\"";
        else if (c == '\\') out += "\\\\";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else if (c < 0x20) {
            // Control character - use unicode escape
            char hex[8];
            snprintf(hex, sizeof(hex), "\\u%04x", c);
            out += hex;
        }
        else if (c >= 0x20 && c < 0x7F) {
            // Printable ASCII - pass through
            out += static_cast<char>(c);
        }
        else if (c >= 0x80) {
            // High byte - validate UTF-8 or escape it
            // Simple UTF-8 validation: check if it's a valid start byte
            int extra_bytes = 0;
            if ((c & 0xE0) == 0xC0) extra_bytes = 1;       // 110xxxxx - 2 byte seq
            else if ((c & 0xF0) == 0xE0) extra_bytes = 2;  // 1110xxxx - 3 byte seq
            else if ((c & 0xF8) == 0xF0) extra_bytes = 3;  // 11110xxx - 4 byte seq

            bool valid_utf8 = (extra_bytes > 0) && (i + extra_bytes < s.size());
            if (valid_utf8) {
                // Check continuation bytes
                for (int j = 1; j <= extra_bytes; j++) {
                    unsigned char cont = static_cast<unsigned char>(s[i + j]);
                    if ((cont & 0xC0) != 0x80) {
                        valid_utf8 = false;
                        break;
                    }
                }
            }

            if (valid_utf8) {
                // Valid UTF-8 sequence - pass through
                out += static_cast<char>(c);
                for (int j = 1; j <= extra_bytes; j++) {
                    out += s[i + j];
                }
                i += extra_bytes;
            } else {
                // Invalid byte - escape as unicode
                char hex[8];
                snprintf(hex, sizeof(hex), "\\u%04x", c);
                out += hex;
            }
        }
        else {
            // DEL character (0x7F) - escape it
            out += "\\u007f";
        }
    }
    return out;
}

const char* actor_type_str(ActorType type) {
    switch (type) {
        case ActorType::Player: return "player";
        case ActorType::Bot: return "bot";
        case ActorType::Loot: return "loot";
        case ActorType::Container: return "container";
        default: return "unknown";
    }
}

std::string build_json(const std::vector<ActorInfo>& actors) {
    std::string json;
    json.reserve(actors.size() * 300 + 128);  // Pre-allocate to avoid O(n²) reallocations
    json = "{\"actors\":[";

    int bots = 0, loot = 0;
    bool first_actor = true;

    for (size_t i = 0; i < actors.size(); i++) {
        const auto& a = actors[i];

        // Skip actors with invalid float values (NaN/Inf would produce invalid JSON)
        if (!std::isfinite(a.location.x) || !std::isfinite(a.location.y) || !std::isfinite(a.location.z) ||
            !std::isfinite(a.distance)) {
            continue;
        }

        char buf[4096];  // Increased buffer size for actors with many fields
        int len = snprintf(buf, sizeof(buf),
            "{\"x\":%.1f,\"y\":%.1f,\"z\":%.1f,\"dist\":%.1f,\"type\":\"%s\"",
            a.location.x, a.location.y, a.location.z,
            a.distance * 100.0f,
            actor_type_str(a.type));

        // Bounds check helper macro - detect overflow and skip actor if it occurs
        bool overflow = false;
        #define SAFE_LEN() do { if (len < 0 || len >= (int)sizeof(buf) - 100) overflow = true; } while(0)
        SAFE_LEN();

        // Screen position (validate finite values)
        if (a.screen_pos.valid && std::isfinite(a.screen_pos.x) && std::isfinite(a.screen_pos.y)) {
            len += snprintf(buf + len, sizeof(buf) - len,
                ",\"sx\":%.1f,\"sy\":%.1f", a.screen_pos.x, a.screen_pos.y);
            SAFE_LEN();
        }

        // Visibility flag
        if (a.is_visible) {
            len += snprintf(buf + len, sizeof(buf) - len, ",\"visible\":true");
            SAFE_LEN();
        }

        // Player name (escape for JSON)
        if (!a.player_name.empty()) {
            std::string escaped_name = json_escape(a.player_name);
            len += snprintf(buf + len, sizeof(buf) - len,
                ",\"player_name\":\"%s\"", escaped_name.c_str());
            SAFE_LEN();
        }

        // Team ID for friend/foe differentiation (255 = unknown)
        if (a.team_id != 255) {
            len += snprintf(buf + len, sizeof(buf) - len, ",\"team\":%d", a.team_id);
            SAFE_LEN();
        }

        // Health values for health bar rendering (only if valid and finite)
        if (a.max_health > 0.0 && std::isfinite(a.health) && std::isfinite(a.max_health)) {
            len += snprintf(buf + len, sizeof(buf) - len,
                ",\"health\":%.0f,\"max_health\":%.0f", a.health, a.max_health);
            SAFE_LEN();
            if (a.armor > 0.0 && std::isfinite(a.armor)) {
                len += snprintf(buf + len, sizeof(buf) - len, ",\"armor\":%.0f", a.armor);
                SAFE_LEN();
            }
        }

        // Bone data for skeleton rendering
        if (!a.bones.empty()) {
            len += snprintf(buf + len, sizeof(buf) - len, ",\"bones\":{");
            SAFE_LEN();
            bool first_bone = true;
            for (const auto& [bone_idx, bp] : a.bones) {
                if (!bp.valid) continue;
                if (!std::isfinite(bp.sx) || !std::isfinite(bp.sy)) continue;

                if (!first_bone) {
                    len += snprintf(buf + len, sizeof(buf) - len, ",");
                }
                first_bone = false;

                len += snprintf(buf + len, sizeof(buf) - len,
                    "\"%d\":{\"sx\":%.1f,\"sy\":%.1f,\"wx\":%.1f,\"wy\":%.1f,\"wz\":%.1f}",
                    bone_idx, bp.sx, bp.sy, bp.wx, bp.wy, bp.wz);
                SAFE_LEN();
                if (overflow) break;  // Stop adding bones if buffer nearly full
            }
            len += snprintf(buf + len, sizeof(buf) - len, "}");
            SAFE_LEN();
        }
        #undef SAFE_LEN

        // Skip this actor if buffer would overflow (malformed JSON protection)
        if (overflow) {
            continue;
        }

        // Add comma separator (after overflow check so we don't leave trailing commas)
        if (!first_actor) {
            json += ",";
        }
        first_actor = false;

        json += buf;
        json += "}";

        if (a.type == ActorType::Bot) bots++;
        if (a.type == ActorType::Loot || a.type == ActorType::Container) loot++;
    }

    char stats[128];
    snprintf(stats, sizeof(stats),
        "],\"stats\":{\"total\":%zu,\"bots\":%d,\"loot\":%d}}\n",
        actors.size(), bots, loot);
    json += stats;

    return json;
}

// =============================================================================
// Signal Handler
// =============================================================================

void signal_handler(int) {
    printf("\n[*] Shutting down...\n");
    g_running = false;
}

// =============================================================================
// RAII Cleanup Guard
// =============================================================================

class CleanupGuard {
public:
    CleanupGuard() = default;
    ~CleanupGuard() {
        if (!dismissed_) {
            g_server.stop();
            g_mem.close();
        }
    }

    void dismiss() { dismissed_ = true; }

    // Non-copyable
    CleanupGuard(const CleanupGuard&) = delete;
    CleanupGuard& operator=(const CleanupGuard&) = delete;

private:
    bool dismissed_ = false;
};

// =============================================================================
// Main
// =============================================================================

int main(int argc, char* argv[]) {
    // Parse command-line arguments
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--debug") == 0 || strcmp(argv[i], "-d") == 0) {
            g_debug_mode = true;
        } else if (strcmp(argv[i], "--verbose") == 0 || strcmp(argv[i], "-v") == 0) {
            g_verbose_mode = true;
            g_debug_mode = true;  // verbose implies debug
        } else if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            printf("Usage: %s [--debug] [--verbose]\n", argv[0]);
            printf("  --debug, -d     Show moderately useful diagnostics\n");
            printf("  --verbose, -v   Show all debug output (implies --debug)\n");
            return 0;
        }
    }

    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);

    printf("=== ARC ESP Server (3D Skeleton + Box) ===\n");
    printf("Screen: %dx%d%s\n\n", SCREEN_W, SCREEN_H,
           g_verbose_mode ? " [VERBOSE]" : (g_debug_mode ? " [DEBUG]" : ""));

    pid_t pid = find_game_pid();
    if (pid == 0) {
        printf("[-] Game not found\n");
        return 1;
    }
    printf("[+] Game PID: %d\n", pid);

    g_base = 0x140000000;

    if (!g_mem.open(pid)) {
        printf("[-] Failed to open memory reader\n");
        return 1;
    }

    // RAII guard ensures cleanup on any exit path after this point
    CleanupGuard cleanup;

    // Re-validate PID after opening to mitigate TOCTOU race condition
    if (!validate_game_pid(pid)) {
        printf("[-] Process changed or exited during initialization (TOCTOU)\n");
        return 1;
    }
    printf("[+] Memory reader connected\n");

    if (!g_server.start(5555)) {
        printf("[-] Failed to start TCP server\n");
        return 1;
    }
    printf("[+] TCP Server on 127.0.0.1:5555\n");

    // Auto-calibration constants
    constexpr uint64_t UWORLD_PTR_BASE_OFF = 0x0DC77CB8;
    constexpr int CALIBRATION_RETRY_SEC = 3;          // Retry calibration every 3s when not calibrated

    printf("\n[*] Running with simplified recalibration (UWorld change only)... Ctrl+C to exit\n\n");

    auto last_perf = std::chrono::steady_clock::now();
    auto last_calibration_attempt = std::chrono::steady_clock::now();
    uint64_t last_read_count = 0;
    bool was_calibrated = false;

    // Helper lambda to attempt calibration
    auto try_calibrate = [&](const char* reason) -> bool {
        printf("\n[RECALIBRATE] %s\n", reason);
        reset_state_for_recalibration();
        g_vtable_classifier.reset();

        uint64_t ptr1 = g_mem.read<uint64_t>(g_base + UWORLD_PTR_BASE_OFF);
        if (calibrate(g_base, ptr1)) {
            printf("[+] Calibrated: UWorld=0x%lx, Level=0x%lx\n", g_uworld_ptr, g_level_ptr);
            printf("[+] Offsets: actors=+0x%X, camera=+0x%X\n",
                   g_calibration.actors_offset, g_calibration.camera_offset);
            was_calibrated = true;
            return true;
        }
        return false;
    };

    while (g_running) {
        auto now = std::chrono::steady_clock::now();

        g_server.accept_clients();

        // If not calibrated, retry periodically
        if (!g_calibration.valid) {
            auto since_attempt = std::chrono::duration_cast<std::chrono::seconds>(
                now - last_calibration_attempt).count();

            if (since_attempt >= CALIBRATION_RETRY_SEC) {
                last_calibration_attempt = now;
                if (!try_calibrate(was_calibrated ? "Waiting for new match..." : "Attempting calibration...")) {
                    // Still not calibrated - broadcast empty and sleep longer
                    g_server.broadcast("{\"actors\":[],\"stats\":{\"total\":0,\"bots\":0,\"loot\":0}}\n");
                    std::this_thread::sleep_for(std::chrono::milliseconds(100));
                    continue;
                }
            } else {
                g_server.broadcast("{\"actors\":[],\"stats\":{\"total\":0,\"bots\":0,\"loot\":0}}\n");
                std::this_thread::sleep_for(std::chrono::milliseconds(100));
                continue;
            }
        }

        // Read view projection from UWorld
        read_view_projection_matrix(g_uworld_ptr);

        // Update world time for visibility checks
        update_world_time(g_uworld_ptr);

        // Get local player pawn for filtering and distance calc
        g_local_pawn = get_local_pawn(g_uworld_ptr);

        auto actors = read_actors(g_uworld_ptr, g_local_pawn);

        // =================================================================
        // Alternative Local Player Detection (bypasses broken GameInstance)
        // =================================================================
        // If GameInstance decryption failed, scan player actors directly to find
        // one with bIsLocalPlayerController flag set
        if (!is_valid_heap_ptr(g_local_pawn)) {
            // Collect ALL actor addresses - local player might be classified as Unknown
            // (no mesh visible in first-person view)
            std::vector<uint64_t> player_addrs;
            for (const auto& a : actors) {
                // Include all actors, prioritizing Player/Bot but including Unknown
                player_addrs.push_back(a.addr);
            }

            // Scan for local controller
            if (!player_addrs.empty()) {
                uint64_t found_pawn = find_local_player_from_actors(player_addrs);
                if (is_valid_heap_ptr(found_pawn)) {
                    g_local_pawn = found_pawn;
                    g_detected_local_player = found_pawn;

                    // Read position from the found pawn
                    uint64_t root = g_mem.read<uint64_t>(found_pawn + ArcOffsets::Actor::ROOT_COMPONENT);
                    if (is_valid_heap_ptr(root)) {
                        double loc[3];
                        if (g_mem.read(root + ArcOffsets::SceneComponent::WORLD_LOCATION_DOUBLE, loc, 24)) {
                            g_detected_local_pos = {loc[0], loc[1], loc[2]};
                            // Update camera position if we found it
                            if (g_camera_pos.x == 0 && g_camera_pos.y == 0 && g_camera_pos.z == 0) {
                                g_camera_pos = g_detected_local_pos;
                            }
                        }
                    }

                    // Remove local player from actors list
                    actors.erase(
                        std::remove_if(actors.begin(), actors.end(),
                            [found_pawn](const ActorInfo& a) { return a.addr == found_pawn; }),
                        actors.end());
                }
            }
        }

        // =================================================================
        // Simplified recalibration: Only recalibrate when UWorld changes
        // =================================================================
        // Previous aggressive recalibration caused actors to "drop" because
        // reset_state_for_recalibration() clears vtable cache and view proj.
        // Now we only recalibrate when the UWorld pointer actually changes,
        // which indicates a map/level change or game restart.
        {
            static uint64_t last_uworld_ptr = 0;

            // Read current UWorld pointer
            uint64_t current_uworld = g_mem.read<uint64_t>(g_base + UWORLD_PTR_BASE_OFF);

            // Check if UWorld pointer changed (map change, game restart)
            if (last_uworld_ptr != 0 && current_uworld != last_uworld_ptr) {
                printf("[STATE] UWorld pointer changed: 0x%lx -> 0x%lx\n", last_uworld_ptr, current_uworld);
                last_calibration_attempt = now;
                try_calibrate("UWorld pointer changed - map/level change");
            }

            last_uworld_ptr = current_uworld;
        }

        // Debug: print actor positions once per second
        static thread_local int debug_counter = 0;
        if (g_verbose_mode && debug_counter++ % DEBUG_LOG_INTERVAL == 0) {
            printf("\n[DEBUG] === Actors this frame ===\n");
            int shown = 0;
            for (const auto& a : actors) {
                if ((a.type == ActorType::Player || a.type == ActorType::Bot) && shown < 10) {
                    printf("[DEBUG] %s @ world(%.0f,%.0f,%.0f) -> screen(%.0f,%.0f) valid=%d dist=%.0fm %s\n",
                           a.type == ActorType::Player ? "PLAYER" : "BOT",
                           a.location.x, a.location.y, a.location.z,
                           a.screen_pos.x, a.screen_pos.y, a.screen_pos.valid ? 1 : 0,
                           a.distance,
                           a.is_visible ? "[VISIBLE]" : "");
                    shown++;
                }
            }
            printf("[DEBUG] View proj valid: %d\n", g_view_proj_valid ? 1 : 0);
        }

        // Apply temporal smoothing to prevent visual flickering
        // Keeps recently-seen actors visible for a few extra frames
        if (g_config.temporal_smoothing_frames > 0) {
            apply_temporal_smoothing(actors);
        }

        std::string json = build_json(actors);
        g_server.broadcast(json);

        auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(now - last_perf);
        if (elapsed.count() >= 1000) {
            uint64_t reads = g_mem.read_count() - last_read_count;
            printf("[PERF] %" PRIu64 " reads/s, %zu actors, %zu clients, %zu cached names\n",
                   reads, actors.size(), g_server.client_count(), g_name_cache.size());
            last_read_count = g_mem.read_count();
            last_perf = now;

            // Cleanup stale cache entries
            cleanup_name_cache();
        }

        std::this_thread::sleep_for(std::chrono::milliseconds(16));
    }

    // CleanupGuard destructor handles g_server.stop() and g_mem.close()
    printf("[*] Goodbye.\n");
    return 0;
}
