/*
 *
 * Build: cmake --build build --target arc_esp
 * Usage: ./arc_esp
 */

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <vector>
#include <string>
#include <unordered_map>
#include <set>
#include <chrono>
#include <thread>
#include <atomic>
#include <mutex>
#include <algorithm>
#include <fcntl.h>
#include <unistd.h>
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

// Allow using the short Offsets::X names (maps to ArcOffsets::Offsets)
namespace Offsets = ArcOffsets::Offsets;

// Screen dimensions (should match your monitor)
constexpr int SCREEN_W = 2560;
constexpr int SCREEN_H = 1440;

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
// Configuration
// =============================================================================

struct Config {
    bool show_bots = true;
    bool show_players = true;
    bool show_loot = true;
    bool show_containers = true;
    bool show_snaplines = true;
    float max_distance = 500.0f;
};

static Config g_config;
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

    uint64_t read_count() const { return read_count_; }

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
            ssize_t sent = send(fd, data.c_str(), data.size(), MSG_NOSIGNAL);
            if (sent < 0) dead.push_back(fd);
        }

        for (int fd : dead) {
            ::close(fd);
            auto it = std::find(clients_.begin(), clients_.end(), fd);
            if (it != std::end(clients_)) clients_.erase(it);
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

// FMinimalViewInfo structure - UE5 with Large World Coordinates uses DOUBLES for location!
// The structure at CameraManager + ViewTarget varies by engine version.
// We'll scan to find the correct layout.
struct FMinimalViewInfo_Floats {
    float location[3];    // 0x00: Camera location (floats - older UE)
    float rotation[3];    // 0x0C: Pitch, Yaw, Roll (FRotator)
    float fov;            // 0x18: Field of view
};

struct FMinimalViewInfo_Doubles {
    double location[3];   // 0x00: Camera location (doubles - UE5 LWC)
    float rotation[3];    // 0x18: Pitch, Yaw, Roll (FRotator)  
    float fov;            // 0x24: Field of view
};

// Complete FMinimalViewInfo structure based on forum layout
// ViewTarget = 0xC30, FMinimalViewInfo at ViewTarget + 0x10 = 0xC40
// Layout: Location (3 doubles, 24 bytes), Rotation (3 floats, 12 bytes), FOV (float, 4 bytes)
// Note: There may be padding between rotation and FOV
struct FMinimalViewInfo_Full {
    double Location[3];       // 0x00 - 0x18 (24 bytes)
    float Rotation_Pitch;     // 0x18 (4 bytes) - rotation around Y axis
    float Rotation_Yaw;       // 0x1C (4 bytes) - rotation around Z axis  
    float Rotation_Roll;      // 0x20 (4 bytes) - rotation around X axis
    // Possible padding here - FOV may be at 0x24 or further
    float _pad1;              // 0x24 (possible padding)
    float _pad2;              // 0x28 (possible padding)
    float _pad3;              // 0x2C (possible padding)
    float FOV;                // 0x30 or 0x34 (your logs show 0xC74 - 0xC40 = 0x34)
};

// Camera info structure for our use
struct CameraInfo {
    double location[3];
    float pitch;      // Rotation.X (Pitch)
    float yaw;        // Rotation.Y (Yaw)
    float roll;       // Rotation.Z (Roll)
    float fov;        // Field of view in degrees
};

CameraInfo g_camera_info = {};
bool g_camera_info_valid = false;

// Cached CameraManager pointer and discovered offset
static uint64_t g_cached_camera_manager = 0;
static uint64_t g_cached_camera_gworld = 0;
static uint64_t g_cached_camera_pc = 0;
static int g_camera_loc_offset = -1;     // Discovered offset to camera location in CameraManager
static int g_camera_rot_offset = -1;     // (unused - rotation now from pawn ComponentToWorld)
static int g_camera_fov_offset = -1;     // Discovered offset to FOV in CameraManager
static bool g_camera_uses_doubles = true; // Whether location uses doubles (UE5 LWC)

// =============================================================================
// Quaternion to Euler Conversion (for ComponentToWorld transform)
// =============================================================================
// UE5 stores rotation in FTransform as a quaternion (FQuat: X, Y, Z, W as doubles)
// We need to convert to Euler angles (Pitch, Yaw, Roll) in degrees

struct FQuat {
    double X, Y, Z, W;
};

struct FRotator {
    float Pitch;  // Rotation around Right axis (Y)
    float Yaw;    // Rotation around Up axis (Z)
    float Roll;   // Rotation around Forward axis (X)
};

// Convert quaternion to rotator (Unreal Engine convention)
// Based on FQuat::Rotator() from UE source
FRotator quat_to_rotator(const FQuat& q) {
    FRotator rot = {};
    
    // Singularity threshold
    const double SINGULARITY_THRESHOLD = 0.4999995;
    const double RAD_TO_DEG = 180.0 / M_PI;
    
    double singularityTest = q.Z * q.X - q.W * q.Y;
    double yawY = 2.0 * (q.W * q.Z + q.X * q.Y);
    double yawX = 1.0 - 2.0 * (q.Y * q.Y + q.Z * q.Z);
    
    if (singularityTest < -SINGULARITY_THRESHOLD) {
        // South pole
        rot.Pitch = -90.0f;
        rot.Yaw = static_cast<float>(atan2(yawY, yawX) * RAD_TO_DEG);
        rot.Roll = static_cast<float>(-rot.Yaw - 2.0 * atan2(q.X, q.W) * RAD_TO_DEG);
    } else if (singularityTest > SINGULARITY_THRESHOLD) {
        // North pole
        rot.Pitch = 90.0f;
        rot.Yaw = static_cast<float>(atan2(yawY, yawX) * RAD_TO_DEG);
        rot.Roll = static_cast<float>(rot.Yaw - 2.0 * atan2(q.X, q.W) * RAD_TO_DEG);
    } else {
        // Normal case
        rot.Pitch = static_cast<float>(asin(2.0 * singularityTest) * RAD_TO_DEG);
        rot.Yaw = static_cast<float>(atan2(yawY, yawX) * RAD_TO_DEG);
        rot.Roll = static_cast<float>(atan2(-2.0 * (q.W * q.X + q.Y * q.Z), 
                                             1.0 - 2.0 * (q.X * q.X + q.Y * q.Y)) * RAD_TO_DEG);
    }
    
    return rot;
}

// Read rotation from Pawn's RootComponent->ComponentToWorld transform
// Returns true if successful, fills out pitch/yaw/roll
// The pawn's ComponentToWorld only has YAW (body rotation), so we also need to
// read PITCH from CameraManager's ViewTarget rotation or scan for it.
bool read_pawn_rotation(uint64_t pawn, float& out_pitch, float& out_yaw, float& out_roll) {
    if (!is_valid_heap_ptr(pawn)) return false;
    
    // Get RootComponent pointer
    uint64_t root_component = g_mem.read<uint64_t>(pawn + ArcOffsets::Actor::ROOT_COMPONENT);
    if (!is_valid_heap_ptr(root_component)) {
        static int fail_count = 0;
        if (fail_count++ % 120 == 0) {
            printf("[ROT] Failed to read RootComponent from pawn 0x%lX\n", pawn);
        }
        return false;
    }
    
    // Try multiple ComponentToWorld offsets (0x360 and 0x370 have both been seen)
    static const int CTW_OFFSETS[] = {
        ArcOffsets::SceneComponent::COMPONENT_TO_WORLD,  // 0x360
        0x370,  // Alternative offset from quick offsets
        0x350,  // Additional candidates
        0x380
    };
    
    bool found_valid = false;
    FQuat rotation_quat = {};
    int used_offset = 0;
    
    for (int ctw_off : CTW_OFFSETS) {
        if (g_mem.read(root_component + ctw_off, &rotation_quat, sizeof(rotation_quat))) {
            // Validate quaternion (should be normalized, so X²+Y²+Z²+W² ≈ 1)
            double len_sq = rotation_quat.X * rotation_quat.X + 
                            rotation_quat.Y * rotation_quat.Y + 
                            rotation_quat.Z * rotation_quat.Z + 
                            rotation_quat.W * rotation_quat.W;
            
            if (len_sq >= 0.9 && len_sq <= 1.1) {
                found_valid = true;
                used_offset = ctw_off;
                break;
            }
        }
    }
    
    if (!found_valid) {
        static int quat_fail = 0;
        if (quat_fail++ % 120 == 0) {
            printf("[ROT] No valid quaternion found in ComponentToWorld\n");
        }
        return false;
    }
    
    // Convert to Euler angles - this gives us YAW from the pawn body
    FRotator euler = quat_to_rotator(rotation_quat);
    out_pitch = euler.Pitch;  // Will likely be 0 - body doesn't tilt
    out_yaw = euler.Yaw;      // This is correct - body yaw
    out_roll = euler.Roll;
    
    // Debug output (first few successful reads)
    static int success_count = 0;
    if (success_count < 10) {
        printf("[ROT] Pawn rotation from ComponentToWorld+0x%X: P=%.1f Y=%.1f R=%.1f (quat: %.3f,%.3f,%.3f,%.3f)\n",
               used_offset, out_pitch, out_yaw, out_roll, 
               rotation_quat.X, rotation_quat.Y, rotation_quat.Z, rotation_quat.W);
        success_count++;
    }
    
    return true;
}

// =============================================================================
// Camera Rotation from PlayerController/CameraManager
// =============================================================================
// The rotation values in CameraManager are NOT the real camera pitch - they're
// small oscillation values (probably camera shake/breathing).
//
// The REAL pitch should be in PlayerController::ControlRotation (offset 0x420)
// which is an FRotator (3 floats: Pitch, Yaw, Roll).
//
// Approach priority:
// 1. PlayerController::ControlRotation (0x420) - standard UE location for aim direction
// 2. Scan CameraManager for values that actually vary -90 to +90 when looking up/down
// 3. Fallback to 0 pitch if nothing found

static int g_camera_pitch_offset = -1;  // Discovered offset for pitch in CameraManager
static bool g_rotation_scan_done = false;
static int g_rotation_scan_attempt = 0;
static int g_camera_rot_base_offset = -1;  // For compatibility with reset function
static uint64_t g_cached_player_controller = 0;  // Cached PC for pitch reading
static bool g_use_pc_for_pitch = false;  // True if pitch comes from PlayerController

// Read camera rotation - tries PlayerController::ControlRotation
// NOTE: ControlRotation uses DOUBLES in this game (LWC), not floats!
// According to forum offsets:
//   Pitch at 0x418 (double)
//   Yaw at 0x420 (double)
//   Roll at 0x428 (double)
// PlayerController pointer must be passed in (or use cached value)
// Returns pitch AND yaw (full rotation)
// Helper: Normalize angle from 0-360 range to -180/+180 range
static inline double normalize_angle_180(double angle) {
    // First normalize to 0-360
    while (angle < 0.0) angle += 360.0;
    while (angle >= 360.0) angle -= 360.0;
    // Now convert to -180/+180
    if (angle > 180.0) angle -= 360.0;
    return angle;
}

// Helper: Normalize pitch angle from 0-360 to -90/+90 range
// UE stores pitch as: looking up = 270-360 (e.g., 347° = -13° = looking slightly up)
//                     looking down = 0-90 (e.g., 13° = looking slightly down)
static inline double normalize_pitch(double pitch) {
    // First normalize to 0-360
    while (pitch < 0.0) pitch += 360.0;
    while (pitch >= 360.0) pitch -= 360.0;
    
    // Convert to -90/+90 range
    // 0-90: looking down (positive pitch in UE convention)
    // 270-360: looking up (negative pitch, e.g., 350° -> -10°)
    if (pitch > 180.0) {
        pitch = pitch - 360.0;  // 350° -> -10°
    }
    // Clamp to valid range
    if (pitch > 90.0) pitch = 90.0;
    if (pitch < -90.0) pitch = -90.0;
    
    return pitch;
}

bool read_camera_rotation_from_pc(uint64_t player_controller, float& out_pitch, float& out_yaw) {
    if (!is_valid_heap_ptr(player_controller)) return false;
    
    // Read Pitch, Yaw, Roll as separate doubles (they are at consecutive 8-byte offsets)
    double pitch = 0, yaw = 0, roll = 0;
    bool ok_pitch = g_mem.read(player_controller + ArcOffsets::Offsets::ControlRotationPitch, &pitch, sizeof(pitch));
    bool ok_yaw = g_mem.read(player_controller + ArcOffsets::Offsets::ControlRotationYaw, &yaw, sizeof(yaw));
    bool ok_roll = g_mem.read(player_controller + ArcOffsets::Offsets::ControlRotationRoll, &roll, sizeof(roll));
    
    if (ok_pitch && ok_yaw) {
        // Check if values are finite (not NaN/Inf)
        if (std::isfinite(pitch) && std::isfinite(yaw)) {
            // Normalize angles - UE stores as 0-360, we need -180/+180 for yaw, -90/+90 for pitch
            double norm_pitch = normalize_pitch(pitch);
            double norm_yaw = normalize_angle_180(yaw);
            
            out_pitch = static_cast<float>(norm_pitch);
            out_yaw = static_cast<float>(norm_yaw);
            
            static int pc_rot_log = 0;
            if (pc_rot_log++ % 60 == 0) {
                printf("[PC_ROT] ControlRotation (doubles): raw P=%.1f->%.1f Y=%.1f->%.1f (offsets 0x%X/0x%X)\n",
                       pitch, norm_pitch, yaw, norm_yaw,
                       ArcOffsets::Offsets::ControlRotationPitch,
                       ArcOffsets::Offsets::ControlRotationYaw);
            }
            return true;
        }
    }
    
    // Debug: log failed reads
    static int fail_log = 0;
    if (fail_log++ < 5) {
        printf("[PC_ROT] ControlRotation read failed: pitch_ok=%d(%.1f) yaw_ok=%d(%.1f)\n",
               ok_pitch, pitch, ok_yaw, yaw);
    }
    
    return false;
}

// Read camera pitch from CameraManager
// Returns true if successful
// This function now primarily uses PlayerController::ControlRotation (doubles)
bool read_camera_pitch_value(uint64_t camera_manager, float& out_pitch) {
    // Primary approach: Use PlayerController::ControlRotation (doubles at 0x418)
    if (is_valid_heap_ptr(g_cached_player_controller)) {
        float yaw_unused;
        if (read_camera_rotation_from_pc(g_cached_player_controller, out_pitch, yaw_unused)) {
            return true;
        }
    }
    
    // Fallback: Try CameraManager if we have a discovered offset
    if (is_valid_heap_ptr(camera_manager) && g_camera_pitch_offset > 0) {
        float pitch = 0.0f;
        if (g_mem.read(camera_manager + g_camera_pitch_offset, &pitch, sizeof(pitch))) {
            if (std::isfinite(pitch) && pitch >= -90.0f && pitch <= 90.0f) {
                out_pitch = pitch;
                return true;
            }
        }
    }
    
    // Discovery: Scan for pitch offset if not yet found
    if (!g_rotation_scan_done && g_rotation_scan_attempt < 60) {
        g_rotation_scan_attempt++;
        
        // === APPROACH 1: Try PlayerController::ControlRotation (doubles) first ===
        if (g_rotation_scan_attempt == 1 && is_valid_heap_ptr(g_cached_player_controller)) {
            double control_rot[3];  // Pitch, Yaw, Roll as doubles
            if (g_mem.read(g_cached_player_controller + ArcOffsets::Controller::CONTROL_ROTATION, 
                          control_rot, sizeof(control_rot))) {
                double raw_pitch = control_rot[0];
                double raw_yaw = control_rot[1];
                
                printf("[PITCH_DISCOVERY] PlayerController+0x%X (doubles): raw P=%.1f Y=%.1f R=%.1f\n",
                       ArcOffsets::Controller::CONTROL_ROTATION, 
                       control_rot[0], control_rot[1], control_rot[2]);
                
                // Check if values are finite and normalize them
                if (std::isfinite(raw_pitch) && std::isfinite(raw_yaw)) {
                    double norm_pitch = normalize_pitch(raw_pitch);
                    printf("[PITCH_DISCOVERY] Using PlayerController::ControlRotation (doubles) for rotation! (normalized P=%.1f)\n", norm_pitch);
                    g_use_pc_for_pitch = true;
                    g_rotation_scan_done = true;
                    out_pitch = static_cast<float>(norm_pitch);
                    return true;
                }
            }
            printf("[PITCH_DISCOVERY] PlayerController ControlRotation failed, scanning CameraManager...\n");
        }
        
        // === APPROACH 2: Scan CameraManager for changing angle values ===
        if (g_rotation_scan_attempt == 1 && is_valid_heap_ptr(camera_manager)) {
            printf("[CAM_ROT] Scanning for camera pitch - LOOK UP AND DOWN!\n");
        }
        
        if (!is_valid_heap_ptr(camera_manager)) return false;
        
        // Read values around where rotation might be (after location doubles at 0xC40)
        uint8_t buf[64];
        if (!g_mem.read(camera_manager + 0xC58, buf, sizeof(buf))) {
            return false;
        }
        
        // Log samples periodically
        if (g_rotation_scan_attempt % 10 == 0) {
            printf("[CAM_ROT] Sample %d: ", g_rotation_scan_attempt);
            for (int i = 0; i < 8; i++) {
                float val = *(float*)(buf + i * 4);
                printf("[+0x%X]=%.1f ", i * 4, val);
            }
            printf("\n");
        }
        
        // Look for individual float values that could be pitch
        // Pitch should be small (typically -90 to 90), and NOT be FOV (~70 or ~90)
        // IMPORTANT: Skip near-zero values during scan - they're likely padding, not pitch
        // The real pitch will have a non-zero value when looking up/down
        for (int off = 0; off <= 32; off += 4) {
            float val = *(float*)(buf + off);
            int actual_offset = 0xC58 + off;
            
            // Skip FOV-like values
            if (fabs(val - 70.0f) < 5.0f) continue;
            if (fabs(val - 90.0f) < 5.0f) continue;
            
            // Skip obviously garbage values
            if (!std::isfinite(val)) continue;
            if (fabs(val) > 360.0f) continue;
            
            // Skip near-zero values - these are likely padding or unused fields
            // Real pitch will be non-zero when player looks up/down
            if (fabs(val) < 0.5f) continue;
            
            // Look for small angle values (typical pitch range)
            if (val >= -90.0f && val <= 90.0f && fabs(val) < 45.0f) {
                // This looks like a valid pitch
                printf("[CAM_ROT] Found potential pitch at 0x%X: %.1f\n", actual_offset, val);
                g_camera_pitch_offset = actual_offset;
                g_camera_rot_base_offset = actual_offset;  // For compatibility
                g_rotation_scan_done = true;
                out_pitch = val;
                return true;
            }
        }
        
        g_rotation_scan_attempt++;
        
        // After enough attempts, default to 0xC5C which showed valid values in logs
        if (g_rotation_scan_attempt >= 59 && g_camera_pitch_offset < 0) {
            printf("[CAM_ROT] No pitch found, defaulting to 0xC5C\n");
            g_camera_pitch_offset = 0xC5C;
            g_camera_rot_base_offset = 0xC5C;
            g_rotation_scan_done = true;
        }
    }
    
    // Try reading from discovered/default offset
    if (g_camera_pitch_offset > 0) {
        float pitch = 0.0f;
        if (g_mem.read(camera_manager + g_camera_pitch_offset, &pitch, sizeof(pitch))) {
            // Debug: log raw values every 30 frames to find where ACTUAL pitch is
            static int pitch_dbg = 0;
            if (pitch_dbg++ % 30 == 0) {
                // Scan a wide range looking for values that could be pitch
                // Read from 0xC00 to 0xD00 and look for angles
                float scan[64];  // 256 bytes = 64 floats
                g_mem.read(camera_manager + 0xC00, scan, sizeof(scan));
                
                printf("[PITCH_SCAN] Looking for changing angle values (current pitch=%+.1f):\n", pitch);
                printf("[PITCH_SCAN]  0xC00: ");
                for (int i = 0; i < 16; i++) {
                    float v = scan[i];
                    // Only print values that look like angles
                    if (std::isfinite(v) && fabs(v) < 360.0f && fabs(v) > 0.1f) {
                        printf("[%X]=%+.1f ", 0xC00 + i*4, v);
                    }
                }
                printf("\n[PITCH_SCAN]  0xC40: ");
                for (int i = 16; i < 32; i++) {
                    float v = scan[i];
                    if (std::isfinite(v) && fabs(v) < 360.0f && fabs(v) > 0.1f) {
                        printf("[%X]=%+.1f ", 0xC00 + i*4, v);
                    }
                }
                printf("\n[PITCH_SCAN]  0xC80: ");
                for (int i = 32; i < 48; i++) {
                    float v = scan[i];
                    if (std::isfinite(v) && fabs(v) < 360.0f && fabs(v) > 0.1f) {
                        printf("[%X]=%+.1f ", 0xC00 + i*4, v);
                    }
                }
                printf("\n[PITCH_SCAN]  0xCC0: ");
                for (int i = 48; i < 64; i++) {
                    float v = scan[i];
                    if (std::isfinite(v) && fabs(v) < 360.0f && fabs(v) > 0.1f) {
                        printf("[%X]=%+.1f ", 0xC00 + i*4, v);
                    }
                }
                printf("\n");
            }
            
            if (std::isfinite(pitch) && pitch >= -90.0f && pitch <= 90.0f) {
                out_pitch = pitch;
                return true;
            }
        }
    }
    
    return false;
}

// Wrapper for compatibility - reads pitch from camera, NOT full rotation
bool read_camera_rotation(uint64_t camera_manager, float& out_pitch, float& out_yaw, float& out_roll) {
    // Only read pitch from CameraManager - yaw comes from pawn
    out_yaw = 0.0f;
    out_roll = 0.0f;
    return read_camera_pitch_value(camera_manager, out_pitch);
}

// Legacy function for backwards compatibility
bool read_camera_pitch(uint64_t camera_manager, float& out_pitch) {
    return read_camera_pitch_value(camera_manager, out_pitch);
}

// Forward declarations for functions needed by camera system
uint64_t decrypt_game_instance(uint64_t uworld);
FVector read_actor_location(uint64_t actor);
uint64_t get_local_pawn(uint64_t uworld);

// =============================================================================
// CameraManager Discovery (forum-based approach)
// =============================================================================
// Scans actors to find CameraManager by checking ViewTarget.Target matches
// either PlayerController or local pawn.

uint64_t get_camera_manager(uint64_t gworld, uint64_t player_controller) {
    // Return cached result if inputs haven't changed
    if (g_cached_camera_gworld == gworld && 
        g_cached_camera_pc == player_controller && 
        g_cached_camera_manager != 0) {
        return g_cached_camera_manager;
    }

    // Inputs changed, reset cache
    g_cached_camera_gworld = gworld;
    g_cached_camera_pc = player_controller;
    g_cached_camera_manager = 0;

    static bool logged_search_start = false;
    if (!logged_search_start) {
        printf("[CAMERA] Searching for CameraManager...\n");
        logged_search_start = true;
    }

    if (!gworld || !player_controller) {
        return 0;
    }

    // Get persistent level
    uint64_t persistent_level = g_mem.read<uint64_t>(gworld + Offsets::PersistentLevel);
    if (!is_valid_heap_ptr(persistent_level)) {
        return 0;
    }

    // Get actors array
    uint64_t actors_ptr = g_mem.read<uint64_t>(persistent_level + Offsets::ActorsList);
    int32_t actor_count = g_mem.read<int32_t>(persistent_level + Offsets::ActorsList + sizeof(uint64_t));

    if (!is_valid_heap_ptr(actors_ptr) || actor_count <= 0 || actor_count > MAX_ACTORS_VALID) {
        return 0;
    }

    // Get local pawn for comparison
    uint64_t local_pawn = g_mem.read<uint64_t>(player_controller + Offsets::AcknowledgedPawn);

    // Scan actors to find CameraManager
    // CameraManager has ViewTarget.Target pointing to PlayerController or Pawn
    for (int i = 0; i < actor_count; i++) {
        uint64_t actor = g_mem.read<uint64_t>(actors_ptr + (i * sizeof(uint64_t)));
        if (!is_valid_heap_ptr(actor)) continue;

        // Read ViewTarget.Target at offset 0xC30
        uint64_t view_target_target = g_mem.read<uint64_t>(actor + Offsets::ViewTarget);

        // Check if this actor's ViewTarget points to our PlayerController or Pawn
        if (view_target_target == player_controller ||
            (is_valid_heap_ptr(local_pawn) && view_target_target == local_pawn)) {
            g_cached_camera_manager = actor;
            printf("[CAMERA] Found CameraManager: 0x%lX (ViewTarget.Target=0x%lX matches PC/Pawn)\n", 
                   actor, view_target_target);
            logged_search_start = false;  // Reset for next search
            return actor;
        }
    }

    return 0;
}

// Track consecutive camera read failures to avoid flickering
static int g_camera_read_fail_count = 0;
constexpr int CAMERA_FAIL_THRESHOLD = 5;  // Keep last valid camera for up to 5 frames

bool read_camera_info(uint64_t uworld) {
    // Get local player controller - decrypt GameInstance first
    uint64_t gi = decrypt_game_instance(uworld);
    if (!is_valid_heap_ptr(gi)) {
        static int gi_fail_count = 0;
        if (gi_fail_count++ % 60 == 0) {
            printf("[CAMERA] Failed: GameInstance invalid after decryption\n");
        }
        // Keep last valid camera info if we had one
        g_camera_read_fail_count++;
        return g_camera_info_valid && g_camera_read_fail_count < CAMERA_FAIL_THRESHOLD;
    }

    uint64_t local_players = g_mem.read<uint64_t>(gi + Offsets::LocalPlayers);
    if (!is_valid_heap_ptr(local_players)) {
        static int lp_fail = 0;
        if (lp_fail++ % 60 == 0) {
            printf("[CAMERA] Failed: LocalPlayers invalid\n");
        }
        g_camera_read_fail_count++;
        return g_camera_info_valid && g_camera_read_fail_count < CAMERA_FAIL_THRESHOLD;
    }

    // Read first local player
    uint64_t local_player = g_mem.read<uint64_t>(local_players);
    if (!is_valid_heap_ptr(local_player)) {
        static int lp0_fail = 0;
        if (lp0_fail++ % 60 == 0) {
            printf("[CAMERA] Failed: LocalPlayer[0] invalid\n");
        }
        g_camera_read_fail_count++;
        return g_camera_info_valid && g_camera_read_fail_count < CAMERA_FAIL_THRESHOLD;
    }

    uint64_t pc = g_mem.read<uint64_t>(local_player + Offsets::PlayerController);
    if (!is_valid_heap_ptr(pc)) {
        printf("[CAMERA] Failed: PlayerController invalid\n");
        return false;
    }
    
    // Cache PlayerController for pitch reading
    g_cached_player_controller = pc;

    // =========================================================================
    // ROTATION: Try PlayerController::ControlRotation first, fallback to CameraManager
    // =========================================================================
    // PlayerController::ControlRotation at 0x420 contains the actual aim direction
    // If that's encrypted, we scan CameraManager for valid rotation values
    
    // We'll read rotation from CameraManager after we find it
    // The rotation scanning will be done along with location scanning below

    // =========================================================================
    // LOCATION: Try CameraManager first, fallback to pawn
    // =========================================================================
    uint64_t pawn = g_mem.read<uint64_t>(pc + Offsets::AcknowledgedPawn);
    FVector pawn_loc = {};
    if (is_valid_heap_ptr(pawn)) {
        pawn_loc = read_actor_location(pawn);
    }

    // Get CameraManager from PlayerController
    // New offset: PlayerCameraManager is at 0xC30 in PlayerController
    uint64_t camera_manager = g_mem.read<uint64_t>(pc + ArcOffsets::PlayerController::PLAYER_CAMERA_MANAGER);
    
    // Fallback to old offset if new one fails
    if (!is_valid_heap_ptr(camera_manager)) {
        camera_manager = g_mem.read<uint64_t>(pc + 0x508);  // Legacy offset
    }
    
    // Last resort: actor scan
    if (!is_valid_heap_ptr(camera_manager)) {
        camera_manager = get_camera_manager(uworld, pc);
    } else {
        static bool logged_cm_source = false;
        if (!logged_cm_source) {
            printf("[CAMERA] Got CameraManager from PlayerController+0x%X: 0x%lX\n", 
                   ArcOffsets::PlayerController::PLAYER_CAMERA_MANAGER, camera_manager);
            logged_cm_source = true;
        }
    }
    
    if (is_valid_heap_ptr(camera_manager)) {
        // Scan to find camera location offset if not yet discovered
        if (g_camera_loc_offset < 0) {
            static int scan_log_count = 0;
            if (scan_log_count++ < 5) {
                printf("[CAMERA] Scanning CameraManager 0x%lX for position (pawn at %.0f,%.0f,%.0f)...\n",
                       camera_manager, pawn_loc.x, pawn_loc.y, pawn_loc.z);
            }
            
            // Read CameraManager memory to scan for location
            uint8_t scan_buf[0x1000];  // Need larger buffer for 0xC40+ offsets
            if (g_mem.read(camera_manager, scan_buf, sizeof(scan_buf))) {
                // Debug: dump key offsets on first scan
                static int dump_count = 0;
                if (dump_count++ < 3) {
                    printf("[CAMERA_DUMP] CameraManager 0x%lX key offsets:\n", camera_manager);
                    // Dump 0xC30 area (ViewTarget)
                    printf("  0xC30: ptr=0x%lX\n", *(uint64_t*)(scan_buf + 0xC30));
                    // Dump 0xC40 area (expected camera location)
                    double* d_c40 = (double*)(scan_buf + 0xC40);
                    printf("  0xC40: (%.1f, %.1f, %.1f) as doubles\n", d_c40[0], d_c40[1], d_c40[2]);
                    // Dump other potential locations
                    double* d_2b0 = (double*)(scan_buf + 0x2B0);
                    printf("  0x2B0: (%.1f, %.1f, %.1f) as doubles\n", d_2b0[0], d_2b0[1], d_2b0[2]);
                    double* d_1a0 = (double*)(scan_buf + 0x1A0);
                    printf("  0x1A0: (%.1f, %.1f, %.1f) as doubles\n", d_1a0[0], d_1a0[1], d_1a0[2]);
                    // Look for values matching pawn X/Y (should be close to 496226, 606270)
                    printf("  Searching for camera position near pawn (%.0f, %.0f, %.0f)...\n",
                           pawn_loc.x, pawn_loc.y, pawn_loc.z);
                    for (int search_off = 0; search_off < 0xD00; search_off += 8) {
                        double* vals = (double*)(scan_buf + search_off);
                        // Check if X and Y are in ballpark of pawn coordinates
                        if (fabs(vals[0] - pawn_loc.x) < 5000 && fabs(vals[1] - pawn_loc.y) < 5000 &&
                            fabs(vals[0]) > 100 && fabs(vals[1]) > 100) {
                            double dist = sqrt(pow(vals[0]-pawn_loc.x, 2) + pow(vals[1]-pawn_loc.y, 2) + pow(vals[2]-pawn_loc.z, 2));
                            printf("  ** Found candidate at 0x%X: (%.1f, %.1f, %.1f) dist=%.1f\n",
                                   search_off, vals[0], vals[1], vals[2], dist);
                        }
                    }
                }
                
                // CameraManager structure:
                // - ViewTarget is at offset 0xC30 (stores Target pointer)
                // - Camera Location (FVector3d) is at ViewTarget+0x10 = 0xC40
                // - Camera Rotation (FRotator) follows Location
                // - FOV follows Rotation
                static const int SCAN_OFFSETS[] = {
                    0xC40, 0xC48, 0xC50,            // Primary: ViewTarget+0x10 (where POV data is)
                    0xC38, 0xC58, 0xC60,            // Nearby alternatives
                    0x2B0, 0x2B8, 0x2C0,            // Alternative POV locations
                    0x1A0, 0x1A8, 0x1B0, 0x1B8,     // Other possible locations
                    0x10, 0x18, 0x20,               // Near start (if CameraManager is just POV data)
                    0x440, 0x448, 0x450             // Legacy offsets
                };

                for (int off : SCAN_OFFSETS) {
                    if (off + 32 > (int)sizeof(scan_buf)) continue;

                    // Try as doubles first (UE5 LWC)
                    double* loc_d = (double*)(scan_buf + off);
                    if (fabs(loc_d[0]) < 10000000 && fabs(loc_d[1]) < 10000000 && fabs(loc_d[2]) < 10000000 &&
                        (fabs(loc_d[0]) > 100 || fabs(loc_d[1]) > 100)) {
                        
                        double dx = loc_d[0] - pawn_loc.x;
                        double dy = loc_d[1] - pawn_loc.y;
                        double dz = loc_d[2] - pawn_loc.z;
                        double dist = sqrt(dx*dx + dy*dy + dz*dz);
                        
                        // Camera should be within reasonable distance of pawn
                        // Third-person camera is typically 100-500 units away
                        // Allow closer for first-person or tight third-person (>10 units)
                        if (dist > 10.0 && dist < 5000.0) {
                            printf("[CAMERA] Found location at offset 0x%X (doubles): (%.1f, %.1f, %.1f) dist=%.1f from pawn\n",
                                   off, loc_d[0], loc_d[1], loc_d[2], dist);
                            g_camera_loc_offset = off;
                            g_camera_uses_doubles = true;
                            
                            // Cache this as valid camera position
                            g_cached_camera_manager = camera_manager;
                            
                            // Scan for FOV (typically 60-120 degrees)
                            bool found_fov = false;
                            for (int fov_gap = 24; fov_gap <= 64 && !found_fov; fov_gap += 4) {
                                int fov_off = off + fov_gap;
                                if (fov_off + 4 <= (int)sizeof(scan_buf)) {
                                    float fov = *(float*)(scan_buf + fov_off);
                                    if (fov > 50.0f && fov < 130.0f) {
                                        g_camera_fov_offset = fov_off;
                                        g_camera_info.fov = fov;
                                        printf("[CAMERA] Found FOV at offset 0x%X: %.1f\n", fov_off, fov);
                                        found_fov = true;
                                    }
                                }
                            }
                            if (!found_fov) {
                                printf("[CAMERA] FOV not found, using default 90.0\n");
                                g_camera_info.fov = 90.0f;
                            }
                            
                            // Rotation now comes from PlayerController::ControlRotation (doubles)
                            printf("[CAMERA] Rotation source: PlayerController::ControlRotation (doubles at 0x%X)\n",
                                   ArcOffsets::Controller::CONTROL_ROTATION);
                            
                            break;
                        } else if (dist < 5000.0 && g_camera_loc_offset < 0) {
                            // Accept as fallback if we haven't found anything better
                            printf("[CAMERA] Candidate location at offset 0x%X (doubles): (%.1f, %.1f, %.1f) dist=%.1f\n",
                                   off, loc_d[0], loc_d[1], loc_d[2], dist);
                        }
                    }

                    // Try as floats
                    float* loc_f = (float*)(scan_buf + off);
                    if (fabs(loc_f[0]) < 10000000 && fabs(loc_f[1]) < 10000000 && fabs(loc_f[2]) < 10000000 &&
                        (fabs(loc_f[0]) > 100 || fabs(loc_f[1]) > 100)) {
                        
                        double dx = loc_f[0] - pawn_loc.x;
                        double dy = loc_f[1] - pawn_loc.y;
                        double dz = loc_f[2] - pawn_loc.z;
                        double dist = sqrt(dx*dx + dy*dy + dz*dz);
                        
                        if (dist < 5000.0 || (pawn_loc.x == 0 && pawn_loc.y == 0)) {
                            printf("[CAMERA] Found location at offset 0x%X (floats): (%.1f, %.1f, %.1f) dist=%.1f\n",
                                   off, loc_f[0], loc_f[1], loc_f[2], dist);
                            g_camera_loc_offset = off;
                            g_camera_uses_doubles = false;
                            g_camera_info.fov = 90.0f;  // Default FOV for float path
                            break;
                        }
                    }
                }
            }
        }

        // Read camera location from CameraManager
        if (g_camera_loc_offset >= 0) {
            bool loc_valid = false;
            if (g_camera_uses_doubles) {
                double loc[3];
                if (g_mem.read(camera_manager + g_camera_loc_offset, loc, sizeof(loc))) {
                    if (fabs(loc[0]) < 50000000 && fabs(loc[1]) < 50000000 && fabs(loc[2]) < 50000000) {
                        g_camera_info.location[0] = loc[0];
                        g_camera_info.location[1] = loc[1];
                        g_camera_info.location[2] = loc[2];
                        loc_valid = true;
                    }
                }
            } else {
                float loc[3];
                if (g_mem.read(camera_manager + g_camera_loc_offset, loc, sizeof(loc))) {
                    if (fabs(loc[0]) < 50000000 && fabs(loc[1]) < 50000000 && fabs(loc[2]) < 50000000) {
                        g_camera_info.location[0] = static_cast<double>(loc[0]);
                        g_camera_info.location[1] = static_cast<double>(loc[1]);
                        g_camera_info.location[2] = static_cast<double>(loc[2]);
                        loc_valid = true;
                    }
                }
            }
            
            // Read FOV if we found it
            if (g_camera_fov_offset >= 0) {
                float fov;
                if (g_mem.read(camera_manager + g_camera_fov_offset, &fov, sizeof(fov))) {
                    if (fov > 30.0f && fov < 150.0f) {
                        g_camera_info.fov = fov;
                    }
                }
            }
            
            // =========================================================================
            // ROTATION: Read from PlayerController::ControlRotation (DOUBLES at 0x418)
            // =========================================================================
            // The new offsets indicate ControlRotation uses doubles, not floats.
            // This gives us accurate pitch, yaw, and roll directly.
            
            bool rot_valid = false;
            if (is_valid_heap_ptr(g_cached_player_controller)) {
                float pc_pitch, pc_yaw;
                if (read_camera_rotation_from_pc(g_cached_player_controller, pc_pitch, pc_yaw)) {
                    g_camera_info.pitch = pc_pitch;
                    g_camera_info.yaw = pc_yaw;
                    rot_valid = true;
                }
            }
            
            // Fallback: Get yaw from pawn body rotation if PC rotation failed
            if (!rot_valid && is_valid_heap_ptr(pawn)) {
                float pawn_pitch, pawn_yaw, pawn_roll;
                if (read_pawn_rotation(pawn, pawn_pitch, pawn_yaw, pawn_roll)) {
                    g_camera_info.yaw = pawn_yaw;
                    g_camera_info.roll = pawn_roll;
                    // Pitch fallback: calculate geometrically
                    constexpr double PAWN_AIM_HEIGHT = 140.0;
                    double cam_to_pawn_x = pawn_loc.x - g_camera_info.location[0];
                    double cam_to_pawn_y = pawn_loc.y - g_camera_info.location[1];
                    double cam_to_pawn_z = (pawn_loc.z + PAWN_AIM_HEIGHT) - g_camera_info.location[2];
                    double horiz_dist = sqrt(cam_to_pawn_x * cam_to_pawn_x + cam_to_pawn_y * cam_to_pawn_y);
                    if (horiz_dist > 10.0) {
                        double pitch_rad = atan2(cam_to_pawn_z, horiz_dist);
                        g_camera_info.pitch = static_cast<float>(pitch_rad * 180.0 / M_PI);
                        if (g_camera_info.pitch > 89.0f) g_camera_info.pitch = 89.0f;
                        if (g_camera_info.pitch < -89.0f) g_camera_info.pitch = -89.0f;
                    }
                    
                    // Debug: log rotation values
                    static int rot_log = 0;
                    if (rot_log++ % 60 == 0) {
                        printf("[ROT] yaw=%.1f (from pawn), pitch=%.1f (geometric fallback)\n",
                               g_camera_info.yaw, g_camera_info.pitch);
                    }
                }
            }
            
            // Ensure FOV is never 0 (would cause division by zero in world_to_screen)
            if (g_camera_info.fov < 30.0f || g_camera_info.fov > 150.0f) {
                g_camera_info.fov = 90.0f;
            }
            
            if (loc_valid) {
                g_camera_pos.x = g_camera_info.location[0];
                g_camera_pos.y = g_camera_info.location[1];
                g_camera_pos.z = g_camera_info.location[2];
                g_camera_info_valid = true;
                g_camera_read_fail_count = 0;  // Reset fail counter on success
                
                static thread_local int dbg = 0;
                if (dbg++ % 60 == 0) {
                    printf("[CAMERA] Loc=(%.1f,%.1f,%.1f) Rot=(P=%.1f Y=%.1f R=%.1f) FOV=%.1f [Loc:CamMgr+0x%X, Rot:PC+0x%X]\n",
                           g_camera_info.location[0], g_camera_info.location[1], g_camera_info.location[2],
                           g_camera_info.pitch, g_camera_info.yaw, g_camera_info.roll, g_camera_info.fov,
                           g_camera_loc_offset, ArcOffsets::Controller::CONTROL_ROTATION);
                }
                return true;
            }
        }
    }

    // ==========================================================================
    // Fallback: Use last known good camera position or derive from PlayerController
    // ==========================================================================
    // IMPORTANT: We avoid using raw pawn location because in third-person view,
    // the pawn moves up/down with animations (running, jumping) while the camera
    // stays more stable. Using pawn_loc directly causes jitter.
    //
    // Improved fallback strategy:
    // 1. Try reading camera location from PlayerCameraManager directly via different offsets
    // 2. If we have a previously cached valid camera position, keep using it (no jitter)
    // 3. Only as last resort, use pawn position + fixed eye height
    
    static double s_last_valid_camera[3] = {0, 0, 0};
    static bool s_have_valid_camera = false;
    
    // Try alternative camera reading: PlayerController -> PlayerCameraManager -> location
    if (is_valid_heap_ptr(pc)) {
        uint64_t camera_mgr = g_mem.read<uint64_t>(pc + ArcOffsets::PlayerController::PLAYER_CAMERA_MANAGER);
        if (is_valid_heap_ptr(camera_mgr)) {
            // Try reading location at multiple offsets
            static const int LOC_OFFSETS[] = {0x10, 0x1A0, 0x1B0, 0x2A0, 0x2B0};
            for (int off : LOC_OFFSETS) {
                double loc[3];
                if (g_mem.read(camera_mgr + off, loc, sizeof(loc))) {
                    // Validate: should be reasonable world coordinates
                    if (fabs(loc[0]) > 100 && fabs(loc[0]) < 50000000 &&
                        fabs(loc[1]) > 100 && fabs(loc[1]) < 50000000 &&
                        fabs(loc[2]) < 50000000) {
                        // Check distance to pawn is reasonable (camera shouldn't be too far)
                        double dx = loc[0] - pawn_loc.x;
                        double dy = loc[1] - pawn_loc.y;
                        double dz = loc[2] - pawn_loc.z;
                        double dist = sqrt(dx*dx + dy*dy + dz*dz);
                        
                        if (dist < 2000.0) {  // Camera within 20m of pawn
                            g_camera_info.location[0] = loc[0];
                            g_camera_info.location[1] = loc[1];
                            g_camera_info.location[2] = loc[2];
                            s_last_valid_camera[0] = loc[0];
                            s_last_valid_camera[1] = loc[1];
                            s_last_valid_camera[2] = loc[2];
                            s_have_valid_camera = true;
                            g_camera_loc_offset = off;
                            
                            printf("[CAMERA_FALLBACK] Found camera at CamMgr+0x%X: (%.0f,%.0f,%.0f)\n",
                                   off, loc[0], loc[1], loc[2]);
                            break;
                        }
                    }
                }
            }
        }
    }
    
    // If we still don't have a camera location, try using last valid or pawn-derived
    if (g_camera_info.location[0] == 0 && g_camera_info.location[1] == 0) {
        if (s_have_valid_camera) {
            // Use cached camera position - keeps overlay stable
            g_camera_info.location[0] = s_last_valid_camera[0];
            g_camera_info.location[1] = s_last_valid_camera[1];
            g_camera_info.location[2] = s_last_valid_camera[2];
        } else if (is_valid_heap_ptr(pawn) && (fabs(pawn_loc.x) > 1.0 || fabs(pawn_loc.y) > 1.0)) {
            // Last resort: derive from pawn with third-person offset
            // Use a fixed camera height to reduce bobbing
            constexpr double CAMERA_HEIGHT_ABOVE_PAWN = 150.0;  // ~1.5m above pawn feet
            constexpr double CAMERA_BEHIND_DISTANCE = 300.0;    // ~3m behind pawn
            
            // Get pawn facing direction
            float pawn_pitch, pawn_yaw, pawn_roll;
            if (read_pawn_rotation(pawn, pawn_pitch, pawn_yaw, pawn_roll)) {
                double yaw_rad = pawn_yaw * M_PI / 180.0;
                
                // Camera position: behind and above pawn
                g_camera_info.location[0] = pawn_loc.x - CAMERA_BEHIND_DISTANCE * cos(yaw_rad);
                g_camera_info.location[1] = pawn_loc.y - CAMERA_BEHIND_DISTANCE * sin(yaw_rad);
                g_camera_info.location[2] = pawn_loc.z + CAMERA_HEIGHT_ABOVE_PAWN;
                
                g_camera_info.yaw = pawn_yaw;
                g_camera_info.roll = pawn_roll;
            } else {
                // Can't get rotation, just use pawn position with height offset
                g_camera_info.location[0] = pawn_loc.x;
                g_camera_info.location[1] = pawn_loc.y;
                g_camera_info.location[2] = pawn_loc.z + CAMERA_HEIGHT_ABOVE_PAWN;
            }
        }
    }
    
    // Read rotation from PlayerController if available
    if (is_valid_heap_ptr(g_cached_player_controller)) {
        float pc_pitch, pc_yaw;
        if (read_camera_rotation_from_pc(g_cached_player_controller, pc_pitch, pc_yaw)) {
            g_camera_info.pitch = pc_pitch;
            g_camera_info.yaw = pc_yaw;
        }
    }
    
    // Validate we have some camera data
    if (fabs(g_camera_info.location[0]) > 1.0 || fabs(g_camera_info.location[1]) > 1.0) {
        g_camera_pos.x = g_camera_info.location[0];
        g_camera_pos.y = g_camera_info.location[1];
        g_camera_pos.z = g_camera_info.location[2];
        
        if (g_camera_info.fov < 30.0f || g_camera_info.fov > 150.0f) {
            g_camera_info.fov = 90.0f;
        }
        
        g_camera_info_valid = true;
        g_camera_read_fail_count = 0;  // Reset fail counter on success
        
        static thread_local int fallback_dbg = 0;
        if (fallback_dbg++ % 60 == 0) {
            printf("[CAMERA] Loc=(%.1f,%.1f,%.1f) Rot=(P=%.1f Y=%.1f R=%.1f) FOV=%.1f [Fallback mode]\n",
                   g_camera_info.location[0], g_camera_info.location[1], g_camera_info.location[2],
                   g_camera_info.pitch, g_camera_info.yaw, g_camera_info.roll, g_camera_info.fov);
        }
        return true;
    }

    // Total failure - increment counter but keep last valid if within threshold
    g_camera_read_fail_count++;
    return g_camera_info_valid && g_camera_read_fail_count < CAMERA_FAIL_THRESHOLD;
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
// Returns false only after multiple consecutive failures to avoid transient drops
static int g_calibration_fail_count = 0;
constexpr int CALIBRATION_FAIL_THRESHOLD = 3;  // Need 3 consecutive failures before recalibrating

bool is_calibration_valid() {
    if (!g_calibration.valid) return false;
    if (!is_valid_heap_ptr(g_uworld_ptr)) {
        g_calibration_fail_count++;
        return g_calibration_fail_count < CALIBRATION_FAIL_THRESHOLD;
    }
    if (!is_valid_heap_ptr(g_level_ptr)) {
        g_calibration_fail_count++;
        return g_calibration_fail_count < CALIBRATION_FAIL_THRESHOLD;
    }

    // Verify UWorld still has valid back-reference
    if (!validate_uworld(g_uworld_ptr)) {
        g_calibration_fail_count++;
        return g_calibration_fail_count < CALIBRATION_FAIL_THRESHOLD;
    }

    // Verify actors array is still readable
    uint64_t actors_data = g_mem.read<uint64_t>(g_level_ptr + g_calibration.actors_offset);
    uint32_t actors_count = g_mem.read<uint32_t>(g_level_ptr + g_calibration.actors_offset + 8);

    if (!is_valid_heap_ptr(actors_data) || actors_count < MIN_ACTORS_VALID || actors_count > MAX_ACTORS_VALID) {
        g_calibration_fail_count++;
        return g_calibration_fail_count < CALIBRATION_FAIL_THRESHOLD;
    }

    // Success - reset fail counter
    g_calibration_fail_count = 0;
    return true;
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
                printf("[VIS] Scanning for WorldTime (waiting for values to change)...\n");
            } else {
                // Compare with previous scan - time should increase
                printf("[VIS] Scanning for WorldTime (candidates that increased):\n");
                for (int i = 0; i < 64; i++) {
                    float delta = scan[i] - last_scan_values[i];
                    // Time should be positive, increasing, and reasonable rate (~1.0/sec)
                    if (scan[i] > MIN_WORLD_TIME && scan[i] < MAX_WORLD_TIME && delta > 0.01f && delta < 5.0f) {
                        int off = 0x180 + i * 4;
                        printf("  offset 0x%X: %.3f (delta=+%.3f)\n", off, scan[i], delta);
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
    if (wt_dbg++ % DEBUG_LOG_INTERVAL == 0) {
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
    // Use the ReadFn helper from arc_decrypt.h with g_mem.read
    ReadFn reader = [](uint64_t addr, void* buf, size_t sz) -> bool {
        return g_mem.read(addr, buf, sz);
    };

    return get_game_instance(reader, (uintptr_t)g_base, uworld);
}

uint64_t get_bone_array(uintptr_t skeletal_mesh) {
    ReadFn reader = [](uint64_t addr, void* buf, size_t sz) -> bool {
        return g_mem.read(addr, buf, sz);
    };

    return ::get_bone_array(reader, skeletal_mesh);
}

// Forward declarations used by local player detection
FVector read_actor_location(uint64_t actor);

uint64_t get_local_pawn(uint64_t uworld) {
    if (!is_valid_heap_ptr(uworld)) return 0;

    // Try decrypting GameInstance first
    uint64_t game_instance = decrypt_game_instance(uworld);
    if (is_valid_heap_ptr(game_instance)) {
        // LocalPlayers array at GameInstance + Offsets::LocalPlayers
        uint64_t lp_array = g_mem.read<uint64_t>(game_instance + ArcOffsets::Offsets::LocalPlayers);
        if (is_valid_heap_ptr(lp_array)) {
            uint64_t lp0 = g_mem.read<uint64_t>(lp_array + 0x0); // first element
            if (is_valid_heap_ptr(lp0)) {
                // PlayerController is often at offset 0xA0 from LocalPlayer
                uint64_t pc = g_mem.read<uint64_t>(lp0 + ArcOffsets::Offsets::PlayerController);
                if (is_valid_heap_ptr(pc)) {
                    uint64_t pawn = g_mem.read<uint64_t>(pc + ArcOffsets::Offsets::AcknowledgedPawn);
                    if (is_valid_heap_ptr(pawn)) return pawn;
                }
            }
        }
    }

    // Fallback: scan Level actors for a local-looking pawn (closest to camera)
    uint64_t actors_data = g_mem.read<uint64_t>(g_level_ptr + ArcOffsets::Offsets::ActorsList);
    uint32_t actors_count = g_mem.read<uint32_t>(g_level_ptr + ArcOffsets::Offsets::ActorsList + 8);
    if (!is_valid_heap_ptr(actors_data) || actors_count == 0) return 0;

    uint64_t best_pawn = 0; double best_dist = 1e12;
    for (uint32_t i = 0; i < actors_count; ++i) {
        uint64_t actor = g_mem.read<uint64_t>(actors_data + 16ULL * i);
        if (!is_valid_heap_ptr(actor)) continue;
        FVector pos = read_actor_location(actor);
        double dist = sqrt((pos.x - g_camera_pos.x)*(pos.x - g_camera_pos.x) + (pos.y - g_camera_pos.y)*(pos.y - g_camera_pos.y) + (pos.z - g_camera_pos.z)*(pos.z - g_camera_pos.z));
        if (dist < best_dist) { best_dist = dist; best_pawn = actor; }
    }
    if (best_dist < 500.0) return best_pawn;
    return 0;
}

FVector2D world_to_screen(const FVector& world_pos) {
    FVector2D result = {};
    
    if (!g_camera_info_valid) {
        return result;  // Camera info not available
    }

    // Convert degrees to radians
    const double PI = 3.14159265358979323846;
    double yaw_rad = g_camera_info.yaw * PI / 180.0;
    double pitch_rad = g_camera_info.pitch * PI / 180.0;

    // Calculate relative position (world - camera)
    double delta_x = world_pos.x - g_camera_info.location[0];
    double delta_y = world_pos.y - g_camera_info.location[1];
    double delta_z = world_pos.z - g_camera_info.location[2];

    // Calculate camera basis vectors (Unreal Engine coordinate system)
    // UE uses: X=forward, Y=right, Z=up
    // Yaw rotates around Z (up) axis
    // Pitch rotates around Y (right) axis
    double cos_pitch = cos(pitch_rad);
    double sin_pitch = sin(pitch_rad);
    double cos_yaw = cos(yaw_rad);
    double sin_yaw = sin(yaw_rad);

    // Forward vector (looking direction in XY plane, then pitched)
    double forward_x = cos_pitch * cos_yaw;
    double forward_y = cos_pitch * sin_yaw;
    double forward_z = sin_pitch;

    // Right vector (perpendicular to forward in XY plane)
    double right_x = -sin_yaw;
    double right_y = cos_yaw;
    double right_z = 0.0;

    // Up vector (cross product of forward and right, adjusted for pitch)
    double up_x = -sin_pitch * cos_yaw;
    double up_y = -sin_pitch * sin_yaw;
    double up_z = cos_pitch;

    // Transform world position to camera space
    double cam_x = delta_x * right_x + delta_y * right_y + delta_z * right_z;
    double cam_y = delta_x * up_x + delta_y * up_y + delta_z * up_z;
    double cam_z = delta_x * forward_x + delta_y * forward_y + delta_z * forward_z;

    // Must be in front of camera
    if (cam_z < 1.0) {
        return result;  // Behind camera
    }

    // Project to screen space using FOV
    double aspect_ratio = (double)SCREEN_W / (double)SCREEN_H;
    double fov_rad = g_camera_info.fov * PI / 180.0;
    double tan_half_fov = tan(fov_rad / 2.0);

    // Screen coordinates - standard projection
    double screen_x = (SCREEN_W / 2.0) + (cam_x / (cam_z * tan_half_fov * aspect_ratio)) * (SCREEN_W / 2.0);
    double screen_y = (SCREEN_H / 2.0) - (cam_y / (cam_z * tan_half_fov)) * (SCREEN_H / 2.0);

    // Debug: Log projection details for close actors to diagnose issues
    static thread_local int dbg_count = 0;
    bool do_dbg = (dbg_count++ < 10);
    if (do_dbg) {
        printf("[W2S_DBG] world=(%.0f,%.0f,%.0f) delta=(%.0f,%.0f,%.0f) cam=(%.1f,%.1f,%.1f) screen=(%.1f,%.1f)\n"
               "          cam_info: loc=(%.0f,%.0f,%.0f) rot=(%.1f,%.1f,%.1f) fov=%.1f aspect=%.2f tan_hfov=%.3f\n",
               world_pos.x, world_pos.y, world_pos.z, delta_x, delta_y, delta_z,
               cam_x, cam_y, cam_z, screen_x, screen_y,
               g_camera_info.location[0], g_camera_info.location[1], g_camera_info.location[2],
               g_camera_info.pitch, g_camera_info.yaw, g_camera_info.roll, g_camera_info.fov,
               aspect_ratio, tan_half_fov);
    }

    // Mark valid only if within reasonable screen bounds (with generous margin for offscreen arrows)
    result.valid = (screen_x >= -500 && screen_x <= SCREEN_W + 500 &&
                    screen_y >= -500 && screen_y <= SCREEN_H + 500);

    result.x = (float)screen_x;
    result.y = (float)screen_y;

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
// Player Name Reading (with decryption)
// =============================================================================

void decode_player_name(uint16_t* buf, int max_len) {
    if (!buf || max_len <= 0) return;

    uint32_t v11 = 0;
    for (int i = 0; i < max_len; i++) {
        uint32_t byte_val = buf[i] & 0xFF;
        if (byte_val == 0) break;

        // FNV-like hash update (must match Python exactly)
        uint32_t inner_term = (16777619u * v11 - 1584397723u);
        uint32_t rotated = rol32(inner_term, 15);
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
    bool do_dbg = (dbg_count++ % DEBUG_LOG_INTERVAL_SLOW == 0);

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
        uint64_t player_state = g_mem.read<uint64_t>(actor + ArcOffsets::Pawn::PLAYER_STATE);

        if (do_dbg) {
            printf("[NAME DBG] fallback: PLAYER_STATE(0x%x) -> 0x%lx valid=%d\n",
                   ArcOffsets::Pawn::PLAYER_STATE, player_state, is_valid_heap_ptr(player_state) ? 1 : 0);
        }

        if (!is_valid_heap_ptr(player_state)) return "";

        // PlayerNamePrivate is an FString at PlayerState + 0x440
        name_ptr = g_mem.read<uint64_t>(player_state + ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE);
        name_len = g_mem.read<uint32_t>(player_state + ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE + 8);

        if (do_dbg) {
            printf("[NAME DBG] fallback: NAME_PRIVATE(0x%x) -> ptr=0x%lx len=%u valid=%d\n",
                   ArcOffsets::PlayerState::PLAYER_NAME_PRIVATE, name_ptr, name_len,
                   is_valid_heap_ptr(name_ptr) ? 1 : 0);
        }
    }

    if (!is_valid_heap_ptr(name_ptr) || name_len == 0 || name_len > 64) return "";

    // Read the wide string (UTF-16)
    uint16_t wbuf[65] = {};
    if (!g_mem.read(name_ptr, wbuf, name_len * 2)) return "";

    if (do_dbg) {
        printf("[NAME DBG] raw wbuf[0..3]: %04x %04x %04x %04x\n", wbuf[0], wbuf[1], wbuf[2], wbuf[3]);
    }

    // Decrypt the name
    decode_player_name(wbuf, name_len);

    if (do_dbg) {
        printf("[NAME DBG] dec wbuf[0..3]: %04x %04x %04x %04x\n", wbuf[0], wbuf[1], wbuf[2], wbuf[3]);
    }

    // Convert to ASCII
    std::string result;
    for (uint32_t i = 0; i < name_len && wbuf[i]; i++) {
        if (wbuf[i] <= 0x7F) {
            result += (char)wbuf[i];
        }
    }

    if (do_dbg) {
        printf("[NAME DBG] result: '%s'\n", result.c_str());
        fflush(stdout);
    }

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
    // ROOT_COMPONENT is at 0x228 (from user-provided offsets)
    // Location is stored as FVector3d (doubles) at offset 0x258 (relative_location, user-verified Feb 2026)
    uint64_t root = g_mem.read<uint64_t>(actor + ArcOffsets::Actor::ROOT_COMPONENT);

    // DEBUG: Log root component reads (first 10 only)
    static thread_local int root_dbg = 0;
    if (root_dbg++ < 10) {
        printf("[LOC_DBG] actor=0x%lx ROOT_COMPONENT(0x%x) -> root=0x%lx valid=%d\n",
               actor, ArcOffsets::Actor::ROOT_COMPONENT, root, is_valid_heap_ptr(root) ? 1 : 0);
    }

    if (!is_valid_heap_ptr(root)) {
        return {};
    }

    // Try WORLD_LOCATION_DOUBLE offset (now at 0x258 - user-verified)
    int loc_offset = ArcOffsets::SceneComponent::WORLD_LOCATION_DOUBLE;
    double loc_d[3];
    
    // Read location from the corrected offset (0x258)
    if (g_mem.read(root + loc_offset, loc_d, sizeof(loc_d))) {
        // Check if it looks like valid world coordinates
        if ((loc_d[0] != 0 || loc_d[1] != 0 || loc_d[2] != 0) &&
            fabs(loc_d[0]) < 1000000 && fabs(loc_d[1]) < 1000000 && fabs(loc_d[2]) < 1000000) {
            // Valid location found
            FVector loc;
            loc.x = static_cast<float>(loc_d[0]);
            loc.y = static_cast<float>(loc_d[1]);
            loc.z = static_cast<float>(loc_d[2]);

            // Debug first few valid locations
            static thread_local int loc_debug = 0;
            if (loc_debug < 5) {
                printf("[LOC] actor=0x%lx root=0x%lx WORLD_LOC(0x%x) -> (%.1f, %.1f, %.1f)\n",
                       actor, root, loc_offset, loc.x, loc.y, loc.z);
                loc_debug++;
            }
            return loc;
        }
    }

    // If the offset gives (0,0,0), try scanning for a non-zero location
    // This can help discover the correct offset dynamically
    static thread_local int scan_attempt = 0;
    if (scan_attempt++ < 100) {  // Only scan first 100 actors
        double scan_locs[128];  // 16 doubles = 128 bytes
        if (g_mem.read(root + 0x100, scan_locs, sizeof(scan_locs))) {
            for (int i = 0; i < 14; i++) {
                if ((scan_locs[i] != 0 || scan_locs[i+1] != 0 || scan_locs[i+2] != 0) &&
                    fabs(scan_locs[i]) < 1000000 && fabs(scan_locs[i+1]) < 1000000 && 
                    fabs(scan_locs[i+2]) < 1000000) {
                    // Found potential location
                    int found_offset = 0x100 + i * 8;
                    if (scan_attempt <= 5) {
                        printf("[LOC_SCAN] Found non-zero location at root+0x%x: (%.1f, %.1f, %.1f)\n",
                               found_offset, scan_locs[i], scan_locs[i+1], scan_locs[i+2]);
                    }
                }
            }
        }
    }

    return {};
}

// Detected local player actor (found by minimum distance to camera)
static uint64_t g_detected_local_player = 0;

// Debug counters for player tracking
static int g_players_found = 0;
static int g_players_added = 0;
static FVector g_detected_local_pos = {};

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
    // Reset cached CameraManager and discovered offsets
    g_cached_camera_manager = 0;
    g_cached_camera_gworld = 0;
    g_cached_camera_pc = 0;
    g_camera_loc_offset = -1;  // Force rescan of camera location offset
    g_camera_rot_offset = -1;  // (unused - rotation now from pawn ComponentToWorld)
    g_camera_fov_offset = -1;  // Force rescan of FOV offset
    g_camera_pitch_offset = -1;  // Force rescan of camera pitch offset
    g_camera_rot_base_offset = -1;  // For compatibility
    g_rotation_scan_attempt = 0;  // Reset rotation scan state
    g_rotation_scan_done = false;  // Reset rotation scan done flag
    g_use_pc_for_pitch = false;   // Reset PC pitch source flag
    g_cached_player_controller = 0;  // Reset cached PlayerController
    g_camera_info_valid = false;
    g_camera_read_fail_count = 0;  // Reset camera fail counter
    g_calibration_fail_count = 0;  // Reset calibration fail counter
    // Note: g_vtable_classifier.reset() is called separately in main loop
}

// Compact prefetch structure - just vtable and root_component
// Mesh and health are read separately only when needed
struct ActorPrefetch {
    uint64_t vtable;               // 0x000
    uint8_t pad0[0x220];          // 0x008-0x227
    uint64_t root_component;       // 0x228
};
static_assert(offsetof(ActorPrefetch, vtable) == 0x0, "VTable offset mismatch");
static_assert(offsetof(ActorPrefetch, root_component) == 0x228, "Root component offset mismatch");

// Actor type identification using vtable fingerprinting
ActorType identify_actor_by_vtable(uint64_t vtable) {
    if (!is_valid_heap_ptr(vtable)) return ActorType::Unknown;
    uint64_t vtable_rva = vtable - g_base;
    return g_vtable_classifier.classify(vtable_rva);
}

std::vector<ActorInfo> read_actors(uint64_t /*uworld*/, uint64_t local_pawn) {
    std::vector<ActorInfo> actors;

    // Get local player position for distance calculation
    FVector local_pos = {};
    if (is_valid_heap_ptr(local_pawn)) {
        local_pos = read_actor_location(local_pawn);
    } else if (is_valid_heap_ptr(g_detected_local_player)) {
        local_pos = g_detected_local_pos;
    } else {
        local_pos = g_camera_pos;
    }

    // Debug: print local player info once per second
    static thread_local int local_dbg = 0;
    if (local_dbg++ % DEBUG_LOG_INTERVAL == 0) {
        printf("[LOCAL] pawn=0x%lx valid=%d pos=(%.0f,%.0f,%.0f) cam=(%.0f,%.0f,%.0f)\n",
               local_pawn, is_valid_heap_ptr(local_pawn) ? 1 : 0,
               local_pos.x, local_pos.y, local_pos.z,
               g_camera_pos.x, g_camera_pos.y, g_camera_pos.z);
        fflush(stdout);
    }

    uint64_t level = g_level_ptr;
    if (!is_valid_heap_ptr(level)) return actors;

    uint64_t actors_data = g_mem.read<uint64_t>(level + g_calibration.actors_offset);
    uint32_t actors_count = g_mem.read<uint32_t>(level + g_calibration.actors_offset + 8);

    if (!is_valid_heap_ptr(actors_data) || actors_count == 0 || actors_count > MAX_ACTORS_VALID) {
        return actors;
    }

    constexpr size_t BATCH_SIZE = 128;
    uint64_t actor_ptrs[BATCH_SIZE];
    ActorPrefetch prefetch[BATCH_SIZE];
    uint64_t root_ptrs[BATCH_SIZE];
    double locations[BATCH_SIZE][3];

    for (uint32_t i = 0; i < actors_count; i += BATCH_SIZE) {
        size_t batch = std::min<size_t>(BATCH_SIZE, actors_count - i);

        // Phase 1: Batch read actor pointers
        if (!g_mem.read(actors_data + i * 8, actor_ptrs, batch * 8)) continue;

        // Phase 2: Batch read actor headers (prefetch CDO, flag, root_component)
        size_t valid_count = 0;
        size_t valid_indices[BATCH_SIZE];

        for (size_t j = 0; j < batch; j++) {
            if (!is_valid_heap_ptr(actor_ptrs[j])) continue;
            if (actor_ptrs[j] == local_pawn) continue;

            if (g_mem.read(actor_ptrs[j], &prefetch[valid_count], sizeof(ActorPrefetch))) {
                root_ptrs[valid_count] = prefetch[valid_count].root_component;
                valid_indices[valid_count] = j;
                valid_count++;
            }
        }

        // Phase 3: Batch read locations and AttachParent from root components
        uint64_t attach_parents[BATCH_SIZE] = {};
        for (size_t k = 0; k < valid_count; k++) {
            if (is_valid_heap_ptr(root_ptrs[k])) {
                g_mem.read(root_ptrs[k] + ArcOffsets::SceneComponent::WORLD_LOCATION_DOUBLE,
                          locations[k], 24);
                // Read AttachParent to filter out attached actors
                // NOTE: ATTACH_PARENT offset 0x1E8 may be WRONG - reading garbage that passes is_valid_heap_ptr
                // This is why ALL actors are being skipped!
                attach_parents[k] = g_mem.read<uint64_t>(root_ptrs[k] + ArcOffsets::SceneComponent::ATTACH_PARENT);
                
                // DEBUG: Log first few AttachParent values
                static thread_local int attach_dbg = 0;
                if (attach_dbg < 5) {
                    printf("[ATTACH_DBG] root=0x%lx offset=0x%x -> attach_parent=0x%lx valid=%d\n",
                           root_ptrs[k], ArcOffsets::SceneComponent::ATTACH_PARENT, attach_parents[k],
                           is_valid_heap_ptr(attach_parents[k]) ? 1 : 0);
                    attach_dbg++;
                    fflush(stdout);
                }
            } else {
                locations[k][0] = locations[k][1] = locations[k][2] = 0;
                attach_parents[k] = 0;
            }
        }

        // Phase 4: Process actors with prefetched data
        for (size_t k = 0; k < valid_count; k++) {
            uint64_t actor = actor_ptrs[valid_indices[k]];
            const ActorPrefetch& pf = prefetch[k];

            // TEMPORARY: Disable AttachParent filter to see if actors render
            // The offset 0x1E8 appears to be WRONG - it reads garbage/random values
            // that pass is_valid_heap_ptr check, causing ALL 600+ actors to be skipped
            // TODO: Find correct ATTACH_PARENT offset
            /*
            // Skip actors that are attached to another actor (child actors, equipment, etc.)
            // These have an AttachParent and would appear as phantom duplicates
            static thread_local int attach_skip_count = 0;
            static thread_local int attach_log = 0;
            if (is_valid_heap_ptr(attach_parents[k])) {
                attach_skip_count++;
                continue;
            }
            if (++attach_log % DEBUG_LOG_INTERVAL == 0 && attach_skip_count > 0) {
                printf("[ATTACH] Skipped %d actors with AttachParent\n", attach_skip_count);
                attach_skip_count = 0;
            }
            */

            // Early distance filter BEFORE type identification
            FVector loc = {locations[k][0], locations[k][1], locations[k][2]};
            float dist = (float)(loc - local_pos).length() / 100.0f;

            // Skip obviously invalid locations
            if (loc.x == 0 && loc.y == 0 && loc.z == 0) continue;

            // Calculate distance to camera for vtable discovery
            float cam_dist = (float)(loc - g_camera_pos).length() / 100.0f;

            // VTable fingerprinting: during discovery, record actor characteristics
            if (!g_vtable_classifier.is_ready()) {
                bool has_mesh = actor_has_mesh(actor);
                bool has_health = actor_has_health(actor);
                g_vtable_classifier.record_actor(actor, pf.vtable, cam_dist,
                                                  has_mesh, has_health, g_mem);
            }

            // Identify type: try CDO first (most stable), fall back to vtable fingerprinting
            ActorType type = identify_actor_by_cdo(actor);

            // Debug: track what happens to players
            bool is_player = (type == ActorType::Player);
            if (is_player) {
                g_players_found++;
                // Debug first few players each second
                static thread_local int dbg_frame = 0;
                if (dbg_frame++ % DEBUG_LOG_INTERVAL == 0 && g_players_found <= 5) {
                    printf("[PLAYER-DBG] Found player at (%.0f,%.0f,%.0f) dist=%.1fm cam_dist=%.1fm\n",
                           loc.x, loc.y, loc.z, dist, cam_dist);
                }
            }

            // If CDO didn't match, try vtable fingerprinting
            if (type == ActorType::Unknown) {
                type = identify_actor_by_vtable(pf.vtable);

                // During discovery, if classifier not ready, treat actors near camera as potential players
                if (!g_vtable_classifier.is_ready() && cam_dist < LOCAL_PLAYER_DIST_THRESHOLD) {
                    uint64_t vtable_rva = pf.vtable - g_base;
                    g_vtable_classifier.set_player_vtable(vtable_rva);
                    type = ActorType::Player;
                }
            }

            // Skip unknown actors (but count them for stats)
            if (type == ActorType::Unknown) continue;

            // Apply distance filter after type is known (always filter, not just when local_pawn valid)
            if (dist > g_config.max_distance || dist < 1.0f) continue;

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

            // Read player name for close players only
            if (type == ActorType::Player && dist < 200.0f) {
                info.player_name = read_player_name(actor);
            }

            // Track players being added
            if (is_player) {
                g_players_added++;
            }

            actors.push_back(info);
        }
    }

    // Report player tracking stats
    static thread_local int report_frame = 0;
    if (++report_frame % DEBUG_LOG_INTERVAL == 0) {
        int players_in_list = 0;
        for (const auto& a : actors) {
            if (a.type == ActorType::Player) players_in_list++;
        }
        printf("[PLAYER-STAT] Found=%d Added=%d InList=%d (before local removal)\n",
               g_players_found, g_players_added, players_in_list);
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
            if (detect_dbg++ % DEBUG_LOG_INTERVAL == 0) {
                printf("[DETECT] Local player: 0x%lx at (%.0f,%.0f,%.0f) dist=%.1fm to camera\n",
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
        if (++dedup_log % DEBUG_LOG_INTERVAL == 0 && actors.size() < initial_count) {
            printf("[DEDUP] Removed %zu duplicate actors (world+screen)\n", initial_count - actors.size());
        }
    }

    // Diagnostic: Detect mirrored actors (position inversion)
    // Check for actors at similar distances from camera but in opposite directions
    {
        static thread_local int mirror_log = 0;
        if (++mirror_log % DEBUG_LOG_INTERVAL == 0) {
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

// Escape a string for JSON (handle control chars, quotes, backslashes)
std::string json_escape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 10);
    for (const unsigned char c : s) {
        if (c == '"') out += "\\\"";
        else if (c == '\\') out += "\\\\";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else if (c < 32) out += " ";  // Skip control chars
        else out += (char)c;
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
    json.reserve(actors.size() * 300 + 128);
    json = "{\"actors\":[";

    int bots = 0, loot = 0;

    for (size_t i = 0; i < actors.size(); i++) {
        const auto& a = actors[i];

        if (i > 0) json += ",";

        char buf[2048];
        int len = snprintf(buf, sizeof(buf),
            "{\"x\":%.1f,\"y\":%.1f,\"z\":%.1f,\"dist\":%.1f,\"type\":\"%s\"",
            a.location.x, a.location.y, a.location.z,
            a.distance * 100.0f,
            actor_type_str(a.type));

        #define SAFE_LEN() do { if (len < 0 || len >= (int)sizeof(buf)) len = (int)sizeof(buf) - 1; } while(0)
        SAFE_LEN();

        // Screen position
        if (a.screen_pos.valid) {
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
        #undef SAFE_LEN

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

int main() {
    signal(SIGINT, signal_handler);
    signal(SIGTERM, signal_handler);

    printf("=== ARC ESP Server (3D Skeleton + Box) ===\n");
    printf("Screen: %dx%d\n\n", SCREEN_W, SCREEN_H);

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
    constexpr uint64_t UWORLD_PTR_BASE_OFF = 0x0DD0FA88;
    constexpr int RECALIBRATE_CHECK_INTERVAL = 60;    // Check every ~1 second
    constexpr int RECALIBRATE_RETRY_DELAY_MS = 2000;  // Wait 2s between retries

    printf("\n[*] Running with auto-recalibration... Ctrl+C to exit\n\n");

    auto last_perf = std::chrono::steady_clock::now();
    auto last_recalibrate_attempt = std::chrono::steady_clock::now();
    uint64_t last_read_count = 0;
    int frames_since_calibration_check = 0;
    bool was_calibrated = false;

    while (g_running) {
        auto now = std::chrono::steady_clock::now();

        g_server.accept_clients();

        // Check calibration validity periodically
        frames_since_calibration_check++;
        if (frames_since_calibration_check >= RECALIBRATE_CHECK_INTERVAL) {
            frames_since_calibration_check = 0;

            if (!g_calibration.valid || !is_calibration_valid()) {
                // Calibration invalid - attempt recalibration
                auto since_last_attempt = std::chrono::duration_cast<std::chrono::milliseconds>(
                    now - last_recalibrate_attempt).count();

                if (since_last_attempt >= RECALIBRATE_RETRY_DELAY_MS) {
                    last_recalibrate_attempt = now;

                    if (was_calibrated) {
                        printf("\n[RECALIBRATE] Match ended or calibration lost, attempting recalibration...\n");
                    } else {
                        printf("[CALIBRATE] Attempting calibration...\n");
                    }

                    // Reset state
                    reset_state_for_recalibration();
                    g_vtable_classifier.reset();

                    // Attempt calibration
                    uint64_t ptr1 = g_mem.read<uint64_t>(g_base + UWORLD_PTR_BASE_OFF);
                    if (calibrate(g_base, ptr1)) {
                        printf("[+] Calibrated: UWorld=0x%lx, Level=0x%lx\n", g_uworld_ptr, g_level_ptr);
                        printf("[+] Offsets: actors=+0x%X, camera=+0x%X\n",
                               g_calibration.actors_offset, g_calibration.camera_offset);
                        was_calibrated = true;
                    } else {
                        if (!was_calibrated) {
                            printf("[CALIBRATE] Waiting for match to start...\n");
                        } else {
                            printf("[RECALIBRATE] Waiting for new match...\n");
                        }
                    }
                }
            }
        }

        // Skip processing if not calibrated
        if (!g_calibration.valid) {
            // Broadcast empty actor list to keep overlay responsive
            g_server.broadcast("{\"actors\":[],\"stats\":{\"total\":0,\"bots\":0,\"loot\":0}}\n");
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            continue;
        }

        // Read camera info (location + rotation + FOV) from PlayerController
        read_camera_info(g_uworld_ptr);

        // Update world time for visibility checks
        update_world_time(g_uworld_ptr);

        // Get local player pawn for filtering and distance calc
        g_local_pawn = get_local_pawn(g_uworld_ptr);

        auto actors = read_actors(g_uworld_ptr, g_local_pawn);

        // Debug: print actor positions once per second
        static thread_local int debug_counter = 0;
        if (debug_counter++ % DEBUG_LOG_INTERVAL == 0) {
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

