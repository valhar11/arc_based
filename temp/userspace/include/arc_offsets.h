/*
 * ARC Raiders SDK Offsets
 * Last updated: Feb 7, 2026
 *
 * IMPORTANT: This game uses Large World Coordinates (LWC):
 *   - Vector: 24 bytes (3x double)
 *   - Rotator: 24 bytes (3x double) - Pitch, Yaw, Roll
 */

#ifndef ARC_OFFSETS_H
#define ARC_OFFSETS_H

#include <cstdint>

namespace ArcOffsets {

//-----------------------------------------------------------------------------
// Base Addresses
//-----------------------------------------------------------------------------
constexpr uint64_t BASE = 0x100200000;          // Wine/Proton load address
constexpr uint64_t WINDOWS_BASE = 0x140000000;  // Windows load address (reference)

// Pointer encryption sentinel value
constexpr uint64_t SENTINEL = 0xaff6372d2d6802ec;

//-----------------------------------------------------------------------------
// Main Offsets (Quick Edit Block)
//-----------------------------------------------------------------------------
namespace Offsets {
    // Base
    constexpr uint64_t UWorld = 0x0DD0FA88ULL;

    // UWorld
    constexpr uint64_t GameInstance = 0x2C0ULL;
    constexpr uint64_t PersistentLevel = 0xD0ULL;
    constexpr uint64_t Levels = 0x248ULL;
    constexpr uint64_t LevelCollections = 0x1F0ULL;

    // Level
    constexpr uint64_t ActorsList = 0x108ULL;
    constexpr uint64_t ActorsCount = 0x110ULL;
    constexpr uint64_t OwningWorld = 0x130ULL;

    // GameInstance
    constexpr uint64_t LocalPlayers = 0x120ULL;

    // LocalPlayer / UPlayer
    constexpr uint64_t PlayerController = 0xA0ULL;

    // AController - CONTROL ROTATION IS DOUBLE!
    constexpr uint64_t ControllerPawn = 0x3E0ULL;
    constexpr uint64_t ControllerCharacter = 0x3F0ULL;
    constexpr uint64_t ControlRotation = 0x418ULL;         // FRotator (3 doubles)
    constexpr uint64_t ControlRotationPitch = 0x418ULL;    // Double
    constexpr uint64_t ControlRotationYaw = 0x420ULL;      // Double
    constexpr uint64_t ControlRotationRoll = 0x428ULL;     // Double

    // APlayerController
    constexpr uint64_t AcknowledgedPawn = 0x3E0ULL;
    constexpr uint64_t PlayerCameraManager = 0xC30ULL;     // APlayerCameraManager*
    constexpr uint64_t IsLocalPlayerController = 0xD80ULL; // bool

    // Actor
    constexpr uint64_t RootComponent = 0x228ULL;

    // Pawn / ACharacter
    constexpr uint64_t PlayerState = 0x3C0ULL;
    constexpr uint64_t Mesh = 0x428ULL;                    // SkeletalMesh
    constexpr uint64_t PlayerName = 0x438ULL;

    // EmbarkCharacterBase
    constexpr uint64_t TeamId = 0x812ULL;

    // AGameStateBase
    constexpr uint64_t PlayerArray = 0x3B8ULL;

    // USceneComponent
    constexpr uint64_t RelativeLocation = 0x258ULL;        // FVector (doubles)
    constexpr uint64_t RelativeRotation = 0x270ULL;        // FRotator (doubles)
    constexpr uint64_t ComponentToWorld = 0x370ULL;        // FTransform

    // Visibility
    constexpr uint64_t BoundsScale = 0x4B8ULL;
    constexpr uint64_t LastSubmitTime = 0x4BCULL;
    constexpr uint64_t LastSubmitTimeOnScreen = 0x4C0ULL;

    // Bones
    constexpr uint64_t BonesMesh = 0x7B0ULL;
    constexpr uint64_t BoneArray = 0x88ULL;
    constexpr uint64_t BoneStride = 0x60ULL;

    // Player State (various offsets)
    constexpr uint64_t PawnPrivate = 0x418ULL;

    // Health
    constexpr uint64_t HealthComponent = 0xD20ULL;
    constexpr uint64_t CachedHealth = 0x668ULL;

    // Inventory
    constexpr uint64_t InventoryComponent = 0xC58ULL;

    // Camera (ViewTarget offset in CameraManager)
    constexpr uint64_t ViewTarget = 0xC30ULL;
}

//-----------------------------------------------------------------------------
// UWorld Structure Offsets
//-----------------------------------------------------------------------------
namespace UWorld {
    constexpr int PERSISTENT_LEVEL = 0xD0;
    constexpr int GAME_INSTANCE = 0x2C0;
    constexpr int LEVELS = 0x248;
    constexpr int LEVEL_COLLECTIONS = 0x1F0;
    constexpr int VIEW_INFO = 0xC30;           // ViewTarget / camera info (legacy)
    constexpr int VIEW_INFO_OLD = 0x198;       // Alternative location
}

//-----------------------------------------------------------------------------
// ULevel Structure Offsets
//-----------------------------------------------------------------------------
namespace ULevel {
    constexpr int ACTORS = 0x108;
    constexpr int ACTORS_COUNT = 0x110;
    constexpr int OWNING_WORLD = 0x130;
}

//-----------------------------------------------------------------------------
// GameInstance Structure Offsets
//-----------------------------------------------------------------------------
namespace GameInstance {
    constexpr int LOCAL_PLAYERS = 0x120;
    constexpr int ENCRYPTED_OFFSET = 0x2A0;
    constexpr uint64_t DECRYPT_XOR_KEY = 0x1554577E835E9F4ULL;
    constexpr uint64_t SHUFFLE_KEY_RVA = 0xAF231F0;
}

//-----------------------------------------------------------------------------
// LocalPlayer Structure Offsets
//-----------------------------------------------------------------------------
namespace LocalPlayer {
    constexpr int PLAYER_CONTROLLER = 0xA0;
}

//-----------------------------------------------------------------------------
// Controller Structure Offsets (AController base)
// NOTE: ControlRotation uses DOUBLES (24 bytes total for 3 components)
//-----------------------------------------------------------------------------
namespace Controller {
    constexpr int PAWN = 0x3E0;                  // class Pawn*
    constexpr int CHARACTER = 0x3F0;             // class Character*
    constexpr int CONTROL_ROTATION = 0x418;      // FRotator (3 doubles: P, Y, R)
    constexpr int CONTROL_ROTATION_PITCH = 0x418; // double
    constexpr int CONTROL_ROTATION_YAW = 0x420;   // double
    constexpr int CONTROL_ROTATION_ROLL = 0x428;  // double
}

//-----------------------------------------------------------------------------
// PlayerController Structure Offsets
//-----------------------------------------------------------------------------
namespace PlayerController {
    constexpr int PAWN = 0x3E0;                         // AController::Pawn
    constexpr int ACKNOWLEDGED_PAWN = 0x3E0;            // Same as Pawn in this version
    constexpr int CONTROL_ROTATION = 0x418;             // FRotator (3 doubles)
    constexpr int PLAYER_CAMERA_MANAGER = 0xC30;        // APlayerCameraManager*
    constexpr int CAMERA_MANAGER = PLAYER_CAMERA_MANAGER; // alias for ESP
    constexpr int IS_LOCAL_PLAYER_CONTROLLER = 0xD80;   // bool

    // Additional offsets from older versions (kept for compatibility)
    constexpr int PLAYER_STATE = 0x3C8;
}

//-----------------------------------------------------------------------------
// Actor/Pawn Structure Offsets
//-----------------------------------------------------------------------------
namespace Actor {
    constexpr int VTABLE = 0x0;
    constexpr int CLASS_DEFAULT_OBJECT = 0x00B0;
    constexpr int ROOT_COMPONENT = 0x228;
    constexpr int PLAYER_STATE = 0x3C0;
    constexpr int CONTROLLER = 0x3E0;
    constexpr int MESH = 0x428;
    constexpr int PLAYER_NAME = 0x438;
    constexpr int TEAM_ID = 0x812;
}

namespace Pawn {
    constexpr int ROOT_COMPONENT = 0x228;
    constexpr int PLAYER_STATE = 0x3C0;
    constexpr int CONTROLLER = 0x3E0;
    constexpr int MESH = 0x428;
    constexpr int HEALTH_COMPONENT = 0xD20;
}

//-----------------------------------------------------------------------------
// USceneComponent Offsets (LWC - uses doubles)
//-----------------------------------------------------------------------------
namespace SceneComponent {
    constexpr int RELATIVE_LOCATION = 0x258;       // FVector (3 doubles)
    constexpr int WORLD_LOCATION_DOUBLE = 0x258;   // Same as RelativeLocation for LWC
    constexpr int RELATIVE_ROTATION = 0x270;       // FRotator (3 doubles)
    constexpr int COMPONENT_TO_WORLD = 0x370;      // FTransform
    constexpr int COMPONENT_VELOCITY = 0x290;      // FVector
    constexpr int PHYSICS_VOLUME = 0x1E0;
    constexpr int ATTACH_PARENT = 0x1E8;
    constexpr int ATTACH_SOCKET_NAME = 0x1F0;
    constexpr int ATTACH_CHILDREN = 0x200;
}

//-----------------------------------------------------------------------------
// USkeletalMeshComponent Offsets
//-----------------------------------------------------------------------------
namespace SkeletalMeshComponent {
    constexpr int BOUNDS_SCALE = 0x4B8;
    constexpr int LAST_SUBMIT_TIME = 0x4BC;
    constexpr int LAST_SUBMIT_TIME_ON_SCREEN = 0x4C0;
    constexpr int CACHED_BONE_SPACE_TRANSFORMS = 0xBB0;
    constexpr int CACHED_COMPONENT_SPACE_TRANSFORMS = 0xBC0;
    constexpr int BONE_STRIDE = 0x60;
}

//-----------------------------------------------------------------------------
// CameraManager Structure Offsets
// NOTE: ViewTarget contains camera location as doubles (LWC)
//-----------------------------------------------------------------------------
namespace CameraManager {
    // ViewTarget structure at offset 0 from CameraManager (read via PlayerController+0xC30)
    constexpr int VIEW_TARGET = 0x0;                    // FViewTarget at start of CameraManager POV data

    // Camera location (FVector with doubles - LWC)
    // These are relative to the ViewTarget structure base
    constexpr int CAMERA_LOCATION = 0x10;               // 3 doubles (24 bytes)
    constexpr int CAMERA_ROTATION = 0x28;               // FRotator - but use ControlRotation instead!
    constexpr int CAMERA_FOV = 0x44;                    // float

    // Absolute offsets in PlayerCameraManager for scanning
    constexpr int CAMERA_SCAN_START = 0x0;
    constexpr int CAMERA_SCAN_END = 0x200;
}

//-----------------------------------------------------------------------------
// PlayerState Structure Offsets
//-----------------------------------------------------------------------------
namespace PlayerState {
    constexpr int SCORE = 0x3A0;
    constexpr int PLAYER_ID = 0x3A4;
    constexpr int COMPRESSED_PING = 0x3A8;
    constexpr int IS_SPECTATOR = 0x3AA;                 // bIsSpectator
    constexpr int IS_A_BOT = 0x3AA;                     // bIsABot (same offset, different bit)
    constexpr int UNIQUE_ID = 0x3D0;
    constexpr int PAWN_PRIVATE = 0x418;
    constexpr int PLAYER_NAME_PRIVATE = 0x438;
}

//-----------------------------------------------------------------------------
// EmbarkPlayerState Offsets (extends PlayerState)
//-----------------------------------------------------------------------------
namespace EmbarkPlayerState {
    constexpr int SQUAD = 0x468;
    constexpr int PARTY_INFO = 0x470;
    constexpr int ABILITY_SYSTEM = 0x488;
    constexpr int PLATFORM_ID_COMPONENT = 0x490;
    constexpr int SQUAD_SLOT_INDEX = 0x4D0;
    constexpr int IS_RECONNECTING = 0x4D4;
    constexpr int LOCATION = 0x4D8;
}

//-----------------------------------------------------------------------------
// PioneerPlayerState Offsets (extends EmbarkPlayerState)
//-----------------------------------------------------------------------------
namespace PioneerPlayerState {
    constexpr int HEALTH_INFO = 0x530;                  // PlayerHealthInfo struct
    constexpr int PLAYER_STATUS = 0x558;
    constexpr int SERVER_STATUS = 0x560;
    constexpr int IS_IN_ENCOUNTER = 0x568;
    constexpr int PIONEER_CHARACTER = 0x570;
    constexpr int CURRENT_PAWN = 0x578;
    constexpr int RESPAWN_INFO = 0x580;
    constexpr int INDOOR_COUNT = 0x5A0;
}

//-----------------------------------------------------------------------------
// PlayerHealthInfo Struct (inside PioneerPlayerState at 0x530)
//-----------------------------------------------------------------------------
namespace PlayerHealthInfo {
    constexpr int HEALTH = 0x00;
    constexpr int MAX_HEALTH = 0x08;
    constexpr int ARMOR = 0x10;
    constexpr int MAX_ARMOR = 0x18;
    constexpr int HAS_BROKEN_ARMOR = 0x20;
    constexpr int IS_DBNO = 0x21;
}

//-----------------------------------------------------------------------------
// HealthComponent Offsets
//-----------------------------------------------------------------------------
namespace HealthComponent {
    constexpr int ARMOR = 0x150;                 // double - current armor (for ESP read)
    constexpr int ARMOR_SLOT = 0x150;
    constexpr int REPAIR_OVER_TIME_STATE = 0x170;
    constexpr int EQUIP_CHARGE_UP_STATE = 0x1D8;
    constexpr int BONE_ARMOR_MAPPING_SETUP = 0x240;
    constexpr int BONE_ARMOR_MAPPING = 0x290;
    constexpr int ARMORED_ZONE = 0x2E0;
    constexpr int MAX_HEALTH = 0x308;
    constexpr int MAX_DBNO_HEALTH = 0x310;
    constexpr int TIME_TO_REVIVE_FROM_DBNO = 0x398;
    constexpr int TIME_TO_REVIVE_FROM_DEAD = 0x3B0;
    constexpr int ARMOR_BREAK_EFFECT = 0x3E0;
    constexpr int ARMOR_FULLY_RECHARGED_EFFECT = 0x400;
    constexpr int CACHED_HEALTH = 0x668;
}

//-----------------------------------------------------------------------------
// ArmorSlot Struct (inside HealthComponent at 0x150)
//-----------------------------------------------------------------------------
namespace ArmorSlot {
    constexpr int HEALTH = 0x00;
    constexpr int HEALTH_PER_PLATE = 0x08;
    constexpr int MITIGATION_PER_PLATE = 0x10;
    constexpr int ARMOR_ITEM = 0x18;
}

//-----------------------------------------------------------------------------
// PioneerPlayerCharacter Offsets
//-----------------------------------------------------------------------------
namespace PioneerPlayerCharacter {
    constexpr int CHARACTER_DATA_ASSET = 0xB80;
    constexpr int FOLLOW_CAMERA = 0xC38;
    constexpr int AIM_COMPONENT = 0xC40;
    constexpr int INVENTORY_COMPONENT = 0xC58;
    constexpr int ARMOR_VISUALIZATION_COMPONENT = 0xC70;
    constexpr int COURIER_COMPONENT = 0xC80;
    constexpr int SKILL_MANAGER_COMPONENT = 0xC88;
    constexpr int HEALTH_COMPONENT = 0xD20;
    constexpr int TAGGING_COMPONENT = 0xD30;
    constexpr int CHARACTER_CUSTOMIZATION_COMPONENT = 0xD38;
    constexpr int LAST_RELEVANT_PLAYER_STATE = 0xE20;
    constexpr int ACTIVE_CAMOUFLAGE = 0x1028;
    constexpr int PLAYER_STATUS_VAR = 0x1240;
    constexpr int CAN_REVIVE_FROM_DEAD = 0x1251;
}

//-----------------------------------------------------------------------------
// TEB/TLS Constants (for emulation)
//-----------------------------------------------------------------------------
namespace TEBConstants {
    constexpr int SELF_PTR = 0x30;
    constexpr int TLS_ARRAY = 0x58;
    constexpr int PEB = 0x60;
    constexpr int TLS_VALIDATION_OFFSET = 0x1448;
    constexpr int TLS_HASH_SEED_OFFSET = 0xC60;
    constexpr uint8_t TLS_HASH_SEED_VALUE = 1;
}

//-----------------------------------------------------------------------------
// TLS Decrypt Context Structure
//-----------------------------------------------------------------------------
namespace TLSDecryptContext {
    constexpr int HASH_BASE = 0xC60;
    constexpr int OBJECT_SLOTS = 0xC70;
    constexpr int XMM_KEYS = 0xCA0;
    constexpr int SLOT_STRIDE = 0x40;
    constexpr int NUM_SLOTS = 8;
    constexpr int VTABLE_CALL_OFFSET = 0x20;
}

//-----------------------------------------------------------------------------
// Name Decryption Constants
//-----------------------------------------------------------------------------
namespace NameCrypto {
    constexpr uint64_t FNAME_XOR_KEY = 0xB0FB84FC00000000ULL;
    constexpr uint32_t FNV_PRIME = 16777619u;
    constexpr uint32_t MIX_CONSTANT = 1263914939u;
    constexpr uint64_t FNAME_XOR_KEY_RVA = 0xAB0A220;
}

//-----------------------------------------------------------------------------
// Decryption Key Storage Locations
//-----------------------------------------------------------------------------
namespace DecryptKeys {
    constexpr uint64_t GAME_INSTANCE_SHUFFLE_KEY = 0xAF231F0;
    constexpr uint64_t OBJECT_ID_XOR_KEY = 0xA9EDF10;
    constexpr uint64_t COMPONENT_SPACE_SHUFFLE_KEY = 0xA9A4B00;
    constexpr uint64_t FNAME_XOR_TABLE = 0xD986830;
    constexpr uint64_t BONE_ARRAY_XOR_KEY = 0xA98E900;
}

//-----------------------------------------------------------------------------
// Actor Type IDs (for HunchClient compatibility)
//-----------------------------------------------------------------------------
namespace HunchClient {
    constexpr uint32_t EACTOR_PLAYER = 0x010E0000;
    constexpr uint32_t EACTOR_ARC_WASP = 0x000A0000;
    constexpr uint32_t EACTOR_TARGET = 0x010A0000;
    constexpr uint32_t EACTOR_CHEST = 0x00080000;
    constexpr uint32_t EACTOR_LOOT = 0x000C0000;
}

//-----------------------------------------------------------------------------
// Actor Visibility Offsets
//-----------------------------------------------------------------------------
namespace ActorRenderTime {
    constexpr int IS_RENDERED_TIME = 0x1C8;
}

//-----------------------------------------------------------------------------
// World Time Offset
//-----------------------------------------------------------------------------
namespace WorldTime {
    constexpr int WORLD_TIME_PRIMARY = 0x1A0;
    constexpr int WORLD_TIME_SCAN_START = 0x180;
    constexpr int WORLD_TIME_SCAN_END = 0x1F0;
}

//-----------------------------------------------------------------------------
// Calibration Offsets
//-----------------------------------------------------------------------------
namespace CalibrationOffsets {
    constexpr int ACTORS_OFFSET_PRIMARY = 0x108;
    constexpr int ACTORS_OFFSET_ALT1 = 0x110;
    constexpr int ACTORS_OFFSET_ALT2 = 0x118;
    constexpr int ACTORS_OFFSET_ALT3 = 0x100;
    constexpr int ACTORS_OFFSET_ALT4 = 0xF8;

    // Camera scanning (relative to CameraManager from PC+0xC30)
    constexpr int CAMERA_SCAN_OFFSETS[] = {
        0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40,   // Near start
        0x1A0, 0x1A8, 0x1B0, 0x1B8, 0x1C0, 0x1C8,   // Further in
        0x440, 0x448, 0x450, 0x458, 0x460           // Legacy offsets
    };
    constexpr int CAMERA_SCAN_OFFSETS_COUNT = 18;
    constexpr int CAMERA_SCAN_BUFFER_SIZE = 0x500;
    constexpr int CAMERA_OFFSET_DEFAULT = 0x10;

    // Rotation discovery offsets (for finding doubles-based rotation)
    constexpr int PC_ROT_DISCOVERY_OFFSETS[] = {
        0x418, 0x420, 0x428, 0x430, 0x410, 0x400
    };
    constexpr int PC_ROT_DISCOVERY_COUNT = 6;
}

//-----------------------------------------------------------------------------
// Helper Functions
//-----------------------------------------------------------------------------

inline uint64_t to_absolute(uint64_t rva) {
    return BASE + rva;
}

inline uint64_t to_rva(uint64_t absolute) {
    return absolute - BASE;
}

inline bool is_code_ptr(uint64_t ptr) {
    return ptr >= BASE && ptr < BASE + 0x20000000;
}

inline bool is_valid_heap_ptr(uint64_t ptr) {
    return ptr > 0x10000ULL && ptr < 0x800000000000ULL;
}

} // namespace ArcOffsets

#endif // ARC_OFFSETS_H
