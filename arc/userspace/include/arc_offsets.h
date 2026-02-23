/*
 * Last updated: Jan 24, 2026
 *
 * Jan 22-24, 2026 forum updates (pg60-pg61):
 *   - PlayerNamePrivate decryption: ROL by 27 (was 15), constant -187400261 (was -1584397723)
 *   - HealthComponent values are DOUBLE (64-bit), not float - reading as float returns 0.0
 *   - ComponentToWorld: 0x320 (was 0x360)
 *   - PlayerArray alternate: 0x3B8 (in addition to 0x3C0, 0x6A0)
 *   - BoneArray seed at 0x7B0, fallback offsets +0x88/+0x98
 *
 * Jan 20, 2026 PATCH changes:
 *   - UWorld: PERSISTENT_LEVEL=0xC0 (was 0xF8), GAME_INSTANCE=0x2A0 (was 0x2E0)
 *   - Actor: ROOT_COMPONENT=0x230, MESH=0x428, TEAM_ID=0x812, PLAYER_NAME=0x438
 *   - HealthComponent: ARMOR=0x150, MAX_HEALTH=0x308, CACHED_HEALTH=0x668
 *   - SkeletalMeshComponent: CACHED_BONE_SPACE=0xBB0, CACHED_COMPONENT_SPACE=0xBC0
 *   - PlayerController: IS_LOCAL=0xD94, CONTROL_ROTATION=0x420
 *   - Decrypt keys: OBJECT_ID=0xA9EDF10, FNAME_TABLE=0xD986830, GI_SHUFFLE=0xAF231F0
 */

#ifndef ARC_OFFSETS_H
#define ARC_OFFSETS_H

#include <cstdint>

namespace ArcOffsets {

// Base address - Wine/Proton loads at 0x100200000, not 0x140000000
// The original Windows base would be 0x140000000
constexpr uint64_t BASE = 0x100200000;
constexpr uint64_t WINDOWS_BASE = 0x140000000;  // For reference

// Pointer encryption sentinel value
constexpr uint64_t SENTINEL = 0xaff6372d2d6802ec;

//-----------------------------------------------------------------------------
// Unicorn Emulation Start Addresses (RVA from module base)
//-----------------------------------------------------------------------------
// These are the entry points for Unicorn emulation to retrieve object pointers.
// The code at these addresses computes/decrypts the actual pointer values.
//
// Usage:
//   1. Set up Unicorn with proper TEB/PEB/TLS (see TEB setup notes below)
//   2. Start emulation at BASE + <RVA>
//   3. The emulated code returns the actual pointer in RAX
//
// TEB Setup for Unicorn:
//   - Allocate buffer for TEB structure
//   - Set GS segment register to point to TEB buffer
//   - TEB+0x30: ThreadLocalStoragePointer array
//   - TEB+0x60: PEB pointer
//   - ThreadLocalStoragePointer[TlsIndex] = TLS slot data

// GWorld accessor - emulate to get current UWorld pointer
// Updated Jan 20, 2026 from forum pg58
constexpr uint64_t GWORLD_ACCESSOR_RVA = 0x39EEB20;      // Function entry (Jan 20)
constexpr uint64_t GWORLD_DECRYPT_ADDR_RVA = 0x39EEB9D;  // Emulator entry point (Jan 20)
constexpr uint64_t GWORLD_DECRYPT_RET_RVA = 0x39EECC4;   // Emulator exit point (Jan 20)
constexpr uint64_t GWORLD_FUNC_END_RVA = 0x39EEE0F;      // Function end (Jan 20)

// Pre-Jan20 versions for reference
constexpr uint64_t GWORLD_ACCESSOR_RVA_JAN14 = 0x39B0E10;
constexpr uint64_t GWORLD_DECRYPT_ALT_RVA = 0x39CAB6D;   // Jan 14 alternative
constexpr uint64_t GWORLD_DECRYPT_ALT_END = 0x39CACA7;
constexpr uint64_t GWORLD_ACCESSOR_RVA_OLD = 0x39CAAD0;  // Jan 10

// GameInstance accessor
// Updated Jan 10, 2026 from forum pg49 (zarboz)
constexpr uint64_t GAME_INSTANCE_ACCESSOR_RVA = 0x2A51980;

// CameraManager accessor
// Updated Jan 10, 2026 from forum pg49 (zarboz)
constexpr uint64_t CAMERA_MANAGER_ACCESSOR_RVA = 0x300D7F0;

// Bone accessor (for skeletal mesh bone transforms)
constexpr uint64_t BONE_ACCESSOR_RVA = 0x3043D8D;

//-----------------------------------------------------------------------------
// VTable RVAs (for object identification)
//-----------------------------------------------------------------------------

// UWorld VTable RVA - Updated Jan 20, 2026 via heap scan
constexpr uint64_t UWORLD_VTABLE_RVA = 0x4B5561F0;  // was 0x4B3994D0

// Actor Manager (object at UWorld+0x80) VTable RVA (legacy - needs verification)
constexpr uint64_t ACTOR_MGR_VTABLE_RVA = 0xb465560;

// Potential Player/Pawn VTable RVAs (observed Dec 2025)
// 0x0b55aaf0 - Low count actors, uses RelativeLocation, may be players
constexpr uint64_t POTENTIAL_PAWN_VTABLE_1 = 0x0b55aaf0;
// Common actor VTables for reference:
// 0x0bde9a10 - Most common (static/scene actors)
// 0x0be90a70 - Second most common (lights/effects?)
// 0x0af74ee0 - Common
// 0x0b26b540 - Common

//-----------------------------------------------------------------------------
// UWorld Structure Offsets (Jan 10, 2026 SDK dump)
//-----------------------------------------------------------------------------

namespace UWorld {
    // Reverted: 0xF8 works in practice, forum doc 0xC0 does not match current build
    constexpr int PERSISTENT_LEVEL = 0xF8;          // class Level* (working value)
    constexpr int GAME_INSTANCE = 0x2A0;            // Encrypted GameInstance pointer (Jan 20, was 0x2E0)

    // ViewInfo array (CachedViewInfoRenderedLastFrame) - NOT encrypted!
    // Contains: view_matrix, projection_matrix, view_projection_matrix, view_to_world
    // Usage: TArray arr = read(UWorld + VIEW_INFO); WorldCachedViewInfo info = read(arr.Data);
    constexpr int VIEW_INFO = 0x1E8;                // TArray<WorldCachedViewInfo> (forum 1.3)
    constexpr int VIEW_INFO_OLD = 0x198;            // Alternate offset

    // From forum section 1.3
    constexpr int LEVEL = 0x210;                    // ULevel* (alternate)
    constexpr int LEVELS = 0x278;                   // TArray<class Level*>

    // Forum doc offset (doesn't match current build)
    constexpr int PERSISTENT_LEVEL_FORUM = 0xC0;    // Forum doc said this, but doesn't work
}

//-----------------------------------------------------------------------------
// ULevel Structure Offsets (Jan 10, 2026 SDK dump)
//-----------------------------------------------------------------------------

namespace ULevel {
    // Reverted: 0x130 works in practice, forum doc 0x128 does not match current build
    constexpr int GAME_STATE_1 = 0x8;               // AGameState* (variant 1)
    constexpr int GAME_STATE_2 = 0x80;              // AGameState* (variant 2)
    constexpr int ACTORS = 0x108;                   // TArray<AActor*> (Jan 20)
    constexpr int ACTORS_ALT = 0x110;               // TArray<AActor*> (alternate)
    constexpr int OWNING_WORLD = 0x130;             // class World* (working value)
    constexpr int OWNING_WORLD_FORUM = 0x128;       // Forum doc said this, but doesn't work

    // Legacy offsets for reference
    constexpr int ACTORS_OLD = 0x100;               // Pre-patch offset
}

//-----------------------------------------------------------------------------
// AGameStateBase Structure Offsets (Jan 22, 2026)
//-----------------------------------------------------------------------------

namespace AGameStateBase {
    // PlayerArray - TArray<APlayerState*>
    // Multiple working offsets reported - try in order
    constexpr int PLAYER_ARRAY = 0x3B8;             // Jan 22 - Confirmed working
    constexpr int PLAYER_ARRAY_ALT1 = 0x3C0;        // Jan 16 - Also works
    constexpr int PLAYER_ARRAY_ALT2 = 0x6A0;        // Older variant
}

//-----------------------------------------------------------------------------
// Actor Manager Structure Offsets
//-----------------------------------------------------------------------------

namespace ActorManager {
    // TArray<AActor*> arrays containing actors
    constexpr int ACTOR_ARRAY_1 = 0x178;  // 191 actors typically
    constexpr int ACTOR_ARRAY_2 = 0x278;  // 192 actors typically
    constexpr int ACTOR_ARRAY_3 = 0x308;  // 10 actors typically
}

//-----------------------------------------------------------------------------
// TEB/TLS Validation for Emulation
//-----------------------------------------------------------------------------

namespace TEBConstants {
    constexpr int SELF_PTR = 0x30;           // TEB self-pointer
    constexpr int TLS_ARRAY = 0x58;          // ThreadLocalStoragePointer array
    constexpr int PEB = 0x60;                // PEB pointer

    // TLS thread filtering - forum-posts-analysis.md section 1.17
    // Thread selection (Jan 18): No need to brute-force threads. Filter using:
    //   if (*(BYTE*)(TLS_block + 0x1448) == 0) continue;  // Skip if zero
    //   if (*(BYTE*)(TLS_block + 0xC60) != 1) continue;   // Must equal 1
    constexpr int TLS_VALIDATION_OFFSET = 0x1448;    // Must be non-zero
    constexpr int TLS_HASH_SEED_OFFSET = 0xC60;      // Must equal 1
    constexpr uint8_t TLS_HASH_SEED_VALUE = 1;
}

//-----------------------------------------------------------------------------
// TLS Decrypt Context Structure (from forum pg56 - jimgege disassembly)
//-----------------------------------------------------------------------------
// The GWorld decrypt routine at 0x39CAB6D uses TLS[0] as follows:
//   1. Computes FNV-1a hash from TLS[0]+0xC60 address
//   2. Uses hash to select slot index (0-7)
//   3. Reads object pointer from TLS[0] + 0xC70 + (index * 0x40)
//   4. Reads XMM decrypt key from TLS[0] + 0xCA0 + (index * 0x40)
//   5. Calls virtual method at [object + 0x20]
//
namespace TLSDecryptContext {
    constexpr int HASH_BASE = 0xC60;         // Base address for FNV-1a hash
    constexpr int OBJECT_SLOTS = 0xC70;      // Array of 8 object pointers (stride 0x40)
    constexpr int XMM_KEYS = 0xCA0;          // Array of 8 XMM128 decrypt keys (stride 0x40)
    constexpr int SLOT_STRIDE = 0x40;        // Distance between slots
    constexpr int NUM_SLOTS = 8;             // Number of slots (selected by hash & 7)

    // Virtual call offset used by this decrypt routine
    constexpr int VTABLE_CALL_OFFSET = 0x20; // NOT 0x1e0 like other accessors!
}

//-----------------------------------------------------------------------------
// GameInstance Structure Offsets (pg48 - zarboz, Jan 2026)
//-----------------------------------------------------------------------------

namespace GameInstance {
    // Updated from forum pg53 (Omdihar) - Jan 14, 2026
    constexpr int LOCAL_PLAYERS = 0xC8;             // TArray<ULocalPlayer*> (was 0x100 in Jan 10)

    // GameInstance decryption - Jan 20, 2026 update
    // from UWorld+0x2A0 (was 0x2E0)
    // Method: PSHUFB with key at base+0xAF231F0, ROL, XOR with 0x1554577E835E9F4
    constexpr int ENCRYPTED_OFFSET = 0x2A0;         // Offset in UWorld (was 0x2E0)
    constexpr uint64_t DECRYPT_XOR_KEY = 0x1554577E835E9F4ULL;  // was 0x4834C6DEA02581C7
    constexpr uint64_t SHUFFLE_KEY_RVA = 0xAF231F0;  // was 0xAF0C930

    // Legacy values (pre-Jan20)
    constexpr int ENCRYPTED_OFFSET_OLD = 0x2E0;
    constexpr uint64_t DECRYPT_XOR_KEY_OLD = 0x4834C6DEA02581C7ULL;
    constexpr uint64_t SHUFFLE_KEY_RVA_OLD = 0xAF0C930;
    constexpr int LOCAL_PLAYERS_OLD_JAN10 = 0x100;  // Jan 10 offset
    constexpr int LOCAL_PLAYERS_OLD = 0xF8;         // Pre-Jan10 offset
}

//-----------------------------------------------------------------------------
// PhysX Pointer Chain
//-----------------------------------------------------------------------------
// Unencrypted path to GameInstance via PhysX DLL
// Usage: ReadChain(physx_base, CHAIN_OFFSETS) -> GameInstance
// NOTE: Likely broken...
//
namespace PhysXChain {
    constexpr uint64_t PHYSX_OFFSET = 0x001E8738;  // PhysX3_x64.dll + this
    constexpr uint64_t CHAIN_OFFSETS[] = {
        0x001E8738,  // PhysX base offset
        0x878,
        0x670,
        0x10,
        0x340,
        0x80,
        0x460        // Final -> GameInstance
    };
    constexpr int CHAIN_LENGTH = 7;
}

//-----------------------------------------------------------------------------
// Alternative Pointer Chains
//-----------------------------------------------------------------------------
// Static pointer chains that don't require decryption
// NOTE: These were from Jan 10 update - may need verification for Jan 14
//
namespace StaticChains {
    // UWorld chain: base + 0x0DCC6788 → +0xA8 → +0x18 → UWorld
    constexpr uint64_t UWORLD_CHAIN_BASE_RVA = 0x0DCC6788;
    constexpr uint64_t UWORLD_CHAIN_OFFSETS[] = { 0xA8, 0x18 };

    // GameInstance chain: base + 0x0DCC66F0 → +0x30 → +0x18 → +0x198 → GameInstance
    constexpr uint64_t GAMEINSTANCE_CHAIN_BASE_RVA = 0x0DCC66F0;
    constexpr uint64_t GAMEINSTANCE_CHAIN_OFFSETS[] = { 0x30, 0x18, 0x198 };
}

//-----------------------------------------------------------------------------
// Decoy World Detection (Jan 14, 2026)
//-----------------------------------------------------------------------------
// New anti-cheat feature: game creates fake/decoy UWorld instances
// Must validate UWorld before using:
// - Check PersistentLevel is valid
// - Check ActorCount is reasonable (>0, <100000)
// - Verify OwningWorld == UWorld (back-reference)
//
namespace DecoyWorldDetection {
    // Validation hints
    constexpr int MIN_ACTOR_COUNT = 1;
    constexpr int MAX_ACTOR_COUNT = 100000;
}

//-----------------------------------------------------------------------------
// LocalPlayer Structure Offsets
//-----------------------------------------------------------------------------

namespace LocalPlayer {
    // Updated Jan 14, 2026
    constexpr int PLAYER_CONTROLLER = 0xA0;     // class PlayerController* (confirmed)
}

//-----------------------------------------------------------------------------
// PlayerController Structure Offsets (Jan 10, 2026 SDK dump)
//-----------------------------------------------------------------------------

namespace PlayerController {
    // Updated Jan 20, 2026
    constexpr int PAWN = 0x3E8;                     // class Pawn* (LocalPawn)
    constexpr int ACKNOWLEDGED_PAWN = 0x3F8;        // class Pawn* (AcknowledgedPawn)
    constexpr int CONTROL_ROTATION = 0x420;         // FRotator (Jan 20)
    constexpr int IS_LOCAL_PLAYER_CONTROLLER = 0xD94; // bool (Jan 20)

    // From earlier versions
    constexpr int PLAYER_STATE = 0x3C8;             // class PlayerState*
    constexpr int CAMERA_VIEW_TARGET = 0x440;       // FMinimalViewInfo
    constexpr int HIDDEN_ACTORS = 0x4D8;            // TArray<class Actor*>
    constexpr int PLAYER_INPUT = 0x638;             // class PlayerInput*
    constexpr int CAMERA_MANAGER = 0x508;           // APlayerCameraManager*
}

//-----------------------------------------------------------------------------
// Actor/Pawn Structure Offsets (Steam Edition)
//-----------------------------------------------------------------------------

namespace Actor {
    // Updated Jan 20, 2026
    constexpr int VTABLE = 0x0;
    constexpr int CLASS_DEFAULT_OBJECT = 0x00B0;    // UClass* (Jan 20)
    constexpr int RELATIVE_LOCATION = 0x164;        // FVector (Jan 20)
    constexpr int ROOT_COMPONENT = 0x228;           // class SceneComponent* (verified via ActorPrefetch)
    constexpr int PLAYER_STATE = 0x3C8;             // APlayerState*
    constexpr int CONTROLLER = 0x3E0;               // AController*/APawn* (Jan 20)
    constexpr int MESH = 0x428;                     // USkeletalMeshComponent* (Jan 20)
    constexpr int PLAYER_NAME = 0x438;              // FString (Jan 20)
    constexpr int CAMERA_VIEW_TARGET = 0x440;       // FViewTarget
    constexpr int TEAM_ID = 0x812;                  // uint8 (Jan 20)
    constexpr int REPLICATE_TEAM_ID = 0x811;        // bool (Jan 20)

    // Legacy
    constexpr int ROOT_COMPONENT_OLD = 0x248;       // Pre-patch RelativeLocation
    constexpr int MESH_OLD = 0x430;                 // Pre-patch Mesh
}

namespace Pawn {
    // Updated Jan 20, 2026 - forum-posts-analysis.md section 1.10a
    constexpr int ROOT_COMPONENT = 0x228;           // class SceneComponent* (verified via ActorPrefetch)
    constexpr int PLAYER_STATE = 0x3C8;             // class PlayerState*
    constexpr int CONTROLLER = 0x3E0;               // class Controller*
    constexpr int MESH = 0x428;                     // class SkeletalMeshComponent* (Jan 20)
    constexpr int HEALTH_COMPONENT = 0xD20;         // UHealthComponent* (Jan 20, was 0xD30)

    // Legacy
    constexpr int HEALTH_COMPONENT_OLD = 0xD30;     // Pre-patch
}

//-----------------------------------------------------------------------------
// UHealthComponent Structure Offsets
//-----------------------------------------------------------------------------
// IMPORTANT (Jan 23, 2026): Health values are stored as DOUBLE (64-bit), NOT float!
// Reading as float returns 0.0. Use: double health = read<double>(comp + CACHED_HEALTH);

namespace HealthComponent {
    // Updated Jan 20, 2026
    // NOTE: All health values are double (64-bit), not float!
    constexpr int ARMOR = 0x150;                    // double - Shield/Armor value (Jan 20, was 0x140)
    constexpr int MAX_HEALTH = 0x308;               // double - Maximum health (Jan 20, was 0x2F8)
    constexpr int CACHED_HEALTH = 0x668;            // double - Current health (Jan 20, was 0x658)

    // Pre-patch offsets
    constexpr int ARMOR_OLD = 0x140;
    constexpr int MAX_HEALTH_OLD = 0x2F8;
    constexpr int CACHED_HEALTH_OLD = 0x658;
}

namespace Controller {
    constexpr int PLAYER_STATE = 0x3B0;             // class PlayerState*
    constexpr int PAWN = 0x3E8;                     // class Pawn*
    constexpr int CHARACTER = 0x3F8;                // class Character*
    constexpr int TRANSFORM_COMPONENT = 0x400;      // class SceneComponent*
    constexpr int CONTROL_ROTATION = 0x420;         // FRotator
}

//-----------------------------------------------------------------------------
// PlayerState Structure Offsets (Jan 10, 2026 SDK dump)
//-----------------------------------------------------------------------------

namespace PlayerState {
    constexpr int ENGINE_MESSAGE_CLASS = 0x3B8;     // UClass*
    constexpr int SAVED_NETWORK_ADDRESS = 0x3C8;    // FString
    constexpr int UNIQUE_ID = 0x3D8;                // FUniqueNetIdRepl
    constexpr int ON_PAWN_SET = 0x410;              // FMulticastInlineDelegate
    constexpr int PAWN_PRIVATE = 0x420;             // class Pawn*
    constexpr int PLAYER_NAME_PRIVATE = 0x438;      // FString (Encrypted) - pg60 #1182
}

namespace Player {
    constexpr int PLAYER_CONTROLLER = 0x98;         // class PlayerController*
    constexpr int CURRENT_NET_SPEED = 0xA0;         // int32
}

//-----------------------------------------------------------------------------
// USkeletalMeshComponent Offsets
//-----------------------------------------------------------------------------

namespace SkeletalMeshComponent {
    // Updated Jan 20, 2026
    constexpr int BOUNDS_SCALE = 0x468;                          // float (Jan 20)
    constexpr int LAST_SUBMIT_TIME = 0x46C;                      // float (Jan 20)
    constexpr int LAST_SUBMIT_TIME_ON_SCREEN = 0x470;            // float (Jan 20)
    constexpr int CACHED_WORLD_SPACE_BOUNDS_UP_TO_DATE = 0x9C1;  // bool (Jan 20)
    constexpr int CACHED_WORLD_OR_LOCAL_SPACE_BOUNDS = 0xA00;    // FBoxSphereBounds (Jan 20)
    // NOTE: These offsets are NOT directly readable - use bone decryption algorithm below
    constexpr int CACHED_BONE_SPACE_TRANSFORMS = 0xBB0;          // TArray<FTransform> - requires decryption
    constexpr int BONE_COUNT = 0xBB8;                            // int32 - may not be accurate
    constexpr int CACHED_COMPONENT_SPACE_TRANSFORMS = 0xBC0;     // TArray<FTransform> - requires decryption

    // Bone array decryption (Jan 23 forum posts pg60 #1189-1191)
    // Algorithm: PSHUFB(mesh+0x7B0, base+KEY_RVA) -> ROL32 by 17 -> XOR -> add index*16+0x98 -> deref
    constexpr int ENCRYPTED_BONE_SEED = 0x7B0;                   // __m128i encrypted seed
    constexpr int BONE_READ_INDEX = 0x7FC;                       // int32 current read index (per Netinho466 pg60 #1190)
    constexpr int COMPONENT_TO_WORLD = 0x320;                    // FTransform (updated Jan 23)
    constexpr uint64_t BONE_XOR_KEY = 0x4834C6DEA02581C7ULL;     // XOR key for decryption
    constexpr uint64_t BONE_SHUFFLE_KEY_RVA = 0xA9A4B00;         // Shuffle key at base + this RVA

    // Bone array result offsets (try 0x88 first, fallback to 0x98)
    constexpr int BONE_ARRAY_PTR_OFFSET = 0x88;
    constexpr int BONE_ARRAY_PTR_OFFSET_ALT = 0x98;

    // Pre-patch offsets (kept for reference)
    constexpr int ENCRYPTED_BONE_ARRAY = 0x7C0;                  // __m128i (Pre-patch)
    constexpr int BONE_INDEX_MULTIPLIER = 0x7F8;                 // int32 (Pre-patch)
    constexpr int BONE_INDEX_MULTIPLIER_ALT = 0x808;             // int32 (Pre-patch)
}

//-----------------------------------------------------------------------------
// Bone Skeleton Indices (from HunchClient v3)
// FTransform is 96 bytes per bone: Rotation(32) + Translation(24) + Scale(24) + Pad(16)
//-----------------------------------------------------------------------------

namespace BoneIndex {
    constexpr int ROOT = 0;
    constexpr int PELVIS = 1;

    // Spine chain
    constexpr int SPINE1 = 2;
    constexpr int SPINE2 = 3;
    constexpr int SPINE3 = 4;
    constexpr int NECK1 = 5;
    constexpr int NECK2 = 6;
    constexpr int HEAD = 7;

    // Left arm
    constexpr int CLAVICLE_L = 8;
    constexpr int UPPER_ARM_L = 9;
    constexpr int LOWER_ARM_L = 10;
    constexpr int HAND_L = 11;

    // Right arm
    constexpr int CLAVICLE_R = 42;
    constexpr int UPPER_ARM_R = 43;
    constexpr int LOWER_ARM_R = 44;
    constexpr int HAND_R = 45;

    // Left leg
    constexpr int THIGH_L = 65;
    constexpr int CALF_L = 66;
    constexpr int FOOT_L = 67;

    // Right leg
    constexpr int THIGH_R = 69;
    constexpr int CALF_R = 70;
    constexpr int FOOT_R = 71;

    // Bone connections for skeleton rendering: {parent, child}
    // Usage: for each pair, draw line from bone[pair.first] to bone[pair.second]
    constexpr int CONNECTIONS[][2] = {
        // Spine to head
        {PELVIS, SPINE3}, {SPINE3, NECK2}, {NECK2, HEAD},
        // Left arm
        {SPINE3, CLAVICLE_L}, {CLAVICLE_L, UPPER_ARM_L}, {UPPER_ARM_L, LOWER_ARM_L},
        // Right arm
        {SPINE3, CLAVICLE_R}, {CLAVICLE_R, UPPER_ARM_R}, {UPPER_ARM_R, LOWER_ARM_R},
        // Left leg
        {PELVIS, THIGH_L}, {THIGH_L, CALF_L}, {CALF_L, FOOT_L},
        // Right leg
        {PELVIS, THIGH_R}, {THIGH_R, CALF_R}, {CALF_R, FOOT_R},
    };
    constexpr int CONNECTION_COUNT = sizeof(CONNECTIONS) / sizeof(CONNECTIONS[0]);

    // Key bones for aim assist (subset for faster reads)
    constexpr int AIM_BONES[] = {HEAD, NECK2, SPINE3, PELVIS, UPPER_ARM_L, UPPER_ARM_R, THIGH_L, THIGH_R};
    constexpr int AIM_BONE_COUNT = sizeof(AIM_BONES) / sizeof(AIM_BONES[0]);
}

//-----------------------------------------------------------------------------
// FTransform Structure (96 bytes per bone)
//-----------------------------------------------------------------------------

namespace FTransform {
    constexpr int ROTATION = 0x00;      // FQuat: 4 doubles (32 bytes)
    constexpr int TRANSLATION = 0x20;   // FVector: 3 doubles (24 bytes)
    constexpr int SCALE = 0x38;         // FVector: 3 doubles (24 bytes)
    constexpr int SIZE = 96;            // Total size with padding
}

//-----------------------------------------------------------------------------
// UPioneerPlayerCharacter Offsets
//-----------------------------------------------------------------------------

namespace PioneerPlayerCharacter {
    constexpr int CHARACTER_DATA_ASSET = 0xB90;
    constexpr int INVENTORY_COMPONENT = 0xC68;
    constexpr int HEALTH_COMPONENT = 0xD30;
    constexpr int FLASHLIGHT_COMPONENT = 0xD50;
    constexpr int PLAYER_STATUS_VAR = 0x12A0;
    constexpr int IS_CROUCHED = 0x678;              // From USceneComponent section
}

//-----------------------------------------------------------------------------
// InventoryComponent Structure Offsets
//-----------------------------------------------------------------------------

namespace InventoryComponent {
    constexpr int IN_HANDS_TABLE = 0x04C0;    // Works Online
    constexpr int EQUIPPED_WEAPON = 0x0530;   // LocalPawnOnly
}

//-----------------------------------------------------------------------------
// SceneComponent Structure Offsets (Jan 10, 2026 SDK dump)
//-----------------------------------------------------------------------------

namespace SceneComponent {
    // Updated Jan 20, 2026 - Location stored as FVector3d (doubles) at 0x1D0
    // UE5 Large World Coordinates uses double precision
    constexpr int WORLD_LOCATION_DOUBLE = 0x1D0;    // FVector3d (3 doubles, 24 bytes) - Jan 20 verified!
    constexpr int RELATIVE_LOCATION_DOUBLE = 0x208; // FVector3d copy (also found at this offset)

    // Legacy float-based offsets (may not work post-Jan20)
    constexpr int COMPONENT_TO_WORLD = 0x360;       // FTransform (was 0x390 / 0x1C0)
    constexpr int RELATIVE_LOCATION = 0x248;        // FVector float (was 0x278)

    // May need verification after Jan 14 update
    constexpr int PHYSICS_VOLUME = 0x1E0;           // TWeakObjectPtr
    constexpr int ATTACH_PARENT = 0x1E8;            // class SceneComponent*
    constexpr int ATTACH_SOCKET_NAME = 0x1F0;       // FName
    constexpr int ATTACH_CHILDREN = 0x200;          // TArray<class SceneComponent*>
    constexpr int RELATIVE_ROTATION = 0x260;        // FRotator (adjusted from RelativeLocation)
    constexpr int RELATIVE_SCALE3D = 0x278;         // FVector (adjusted)
    constexpr int COMPONENT_VELOCITY = 0x290;       // FVector (adjusted)

    // World space location (from ComponentToWorld transform) - Outdated
    // NOTE: These are COMPUTED, not direct offsets - use COMPONENT_TO_WORLD + 0x30 for position
    constexpr int WORLD_LOCATION = COMPONENT_TO_WORLD + 0x30;  // FVector in FTransform
    constexpr int ABSOLUTE_LOCATION = WORLD_LOCATION;           // Alias

    // Legacy offsets for reference
    constexpr int COMPONENT_TO_WORLD_OLD_JAN10 = 0x390;  // Jan 10
    constexpr int RELATIVE_LOCATION_OLD_JAN10 = 0x278;   // Jan 10
    constexpr int RELATIVE_LOCATION_OLD = 0x1F0;         // Pre-Jan10
    constexpr int RELATIVE_ROTATION_OLD = 0x208;         // Pre-Jan10
}

//-----------------------------------------------------------------------------
// FString Structure
//-----------------------------------------------------------------------------

namespace FString {
    // Pointer to TCHAR (uint16_t*) buffer
    constexpr int DATA = 0x0;
    // Number of characters (including null terminator sometimes)
    constexpr int LENGTH = 0x8;
}

//-----------------------------------------------------------------------------
// Name Decryption Constants
//-----------------------------------------------------------------------------
// GetNamePrivate decryption algorithm:
//   v3 = ROL4(((addr + 0x10) >> 32) + FNV_PRIME * ROL4(FNV_PRIME * ROL4(addr + 0x10, 14) + MIX_CONSTANT, 20) + MIX_CONSTANT, 14)
//   v25 = FNV_PRIME * ((FNV_PRIME * v3 + MIX_CONSTANT) >> 12) + MIX_CONSTANT
//   block = 32 * (((v25 ^ BYTE2(v25)) & 3) ^ 2)
//   si128 = Read<__m128i>(addr + block + 32)
//   v27 = XOR(OR(SHL64(si128, 0x15), SHR64(si128, 0x2B)), Read<__m128i>(ProcessBase + XOR_KEY_RVA))
//   result = ROL8(OR(SHL16(v27, 0xF), SHR16(v27, 1)).u64[0], 32)

namespace NameCrypto {
    // FName::ToString XOR key changed
    constexpr uint64_t FNAME_XOR_KEY = 0xB0FB84FC00000000ULL;  // New key from pg53

    // FNV-1a prime used in name encryption
    constexpr uint32_t FNV_PRIME = 16777619u;       // 0x1000193

    // Constant used in name encryption mixing
    constexpr uint32_t MIX_CONSTANT = 1263914939u;  // 0x4B5C2EBB - from jouh's code

    // Legacy mix constant (may be version-specific)
    constexpr uint32_t MIX_CONSTANT_LEGACY = 0x78BFF4D9;

    // Multiplier for XOR key generation
    constexpr int32_t KEY_MULTIPLIER = -109;

    // FName XOR Key location
    constexpr uint64_t FNAME_XOR_KEY_RVA = 0xAB0A220;

    // Legacy XOR key location
    constexpr uint64_t FNAME_XOR_KEY_RVA_LEGACY = 0xD99E7F0;
}

//-----------------------------------------------------------------------------
// Decryption Key Storage Locations
//-----------------------------------------------------------------------------

namespace DecryptKeys {
    // Jan 20, 2026 offsets
    constexpr uint64_t GAME_INSTANCE_SHUFFLE_KEY = 0xAF231F0;   // GameInstance PSHUFB shuffle key
    constexpr uint64_t OBJECT_ID_XOR_KEY = 0xA9EDF10;           // ObjectID XOR key (Jan 20)
    constexpr uint64_t COMPONENT_SPACE_SHUFFLE_KEY = 0xA9A4B00; // ComponentSpaceTransforms shuffle key
    constexpr uint64_t FNAME_XOR_TABLE = 0xD986830;             // FName XOR table (Jan 20)

    // Pre-patch offsets
    constexpr uint64_t GAME_INSTANCE_SHUFFLE_KEY_OLD = 0xAF0C930;
    constexpr uint64_t BONE_ARRAY_XOR_KEY = 0xA98E900;          // BoneArray XOR key (Pre-patch)
    constexpr uint64_t OBJECT_ID_XOR_KEY_OLD = 0xA9D7EB0;
    constexpr uint64_t FNAME_XOR_KEY_OLD = 0xA9BCDA0;
}

//-----------------------------------------------------------------------------
// Bone/Skeletal Mesh Decryption (Updated Dec 2025)
//-----------------------------------------------------------------------------
//
// Method 1 (Dec 22 - confirmed working):
//   xorMask = read<__m128i>(base + XOR_MASK_RVA)
//   si128 = read<__m128i>(mesh + ENCRYPTED_BONE_PTR)
//   shuffled = _mm_shufflelo_epi16(si128, SHUFFLE_MASK)
//   result = _mm_xor_si128(shuffled, xorMask).m128i_u64[0]
//   offset = 16LL * read<int>(mesh + BONE_INDEX)
//   return result + offset + BONE_ARRAY_OFFSET
//
// Method 2 (Dec 17 - alternative):
//   xorMask = read<__m128i>(base + XOR_MASK_ALT_RVA)
//   si128 = read<__m128i>(mesh + 0x7C0)
//   rotated = _mm_or_si128(_mm_slli_epi64(si128, 0xD), _mm_srli_epi64(si128, 0x33))
//   shuffled = _mm_shufflelo_epi16(rotated, 147)
//   result = _mm_xor_si128(shuffled, xorMask).m128i_u64[0]
//   offset = 16LL * read<int>(mesh + 0x820)
//   return result + offset + 0xC0
//

namespace BoneDecrypt {
    //Jan 14, 2026
    constexpr uint64_t XOR_MASK_RVA = 0xA98E900;     // BoneArray decryption key

    // Legacy XOR mask locations
    constexpr uint64_t XOR_MASK_OLD = 0xAAC0B60;    // Method 1
    constexpr uint64_t XOR_MASK_ALT_RVA = 0xA98C9F0; // Method 2

    // Offsets in SkeletalMeshComponent - Method 1
    constexpr int ENCRYPTED_BONE_PTR = 0x760;    // __m128i to decrypt
    constexpr int BONE_INDEX = 0x7E8;            // int32 offset multiplier

    // Offsets in SkeletalMeshComponent - Method 2
    constexpr int ENCRYPTED_BONE_PTR_ALT = 0x7C0;
    constexpr int BONE_INDEX_ALT = 0x820;

    // Shuffle mask for PSHUFLW - Method 1
    constexpr uint8_t SHUFFLE_MASK = 210;        // 0xD2

    // Shuffle mask - Method 2
    constexpr uint8_t SHUFFLE_MASK_ALT = 147;    // 0x93

    // Final offset added to decrypted result - Method 1
    constexpr int BONE_ARRAY_OFFSET = 0x110;

    // Final offset - Method 2
    constexpr int BONE_ARRAY_OFFSET_ALT = 0xC0;
}

//-----------------------------------------------------------------------------
// Integrity Check Patch Point
//-----------------------------------------------------------------------------

namespace IntegrityCheck {
    // GWorld accessor integrity check - near GWorld accessor
    // Updated Jan 14, 2026 - adjusted for new GWorld RVA 0x39B0E10
    constexpr uint64_t GWORLD_CHECK_RVA = 0x39B0E26;  // Approximate - needs verification
}

//-----------------------------------------------------------------------------
// Property Name Decryption (get_property_nameprivate)
//-----------------------------------------------------------------------------
//
// Decrypts FName from property structure:
//   1. Read __m128i from property + 0x40
//   2. Read key from BASE + PROPERTY_KEY_RVA
//   3. Apply: OR(SHL(v21, 6), SHR(v21, 10))
//   4. PSHUFLW with mask 147 (0x93)
//   5. XOR with key
//   6. ROTL64 by 32
//   7. Result lower 32 bits = FName index
//
namespace PropertyName {
    constexpr int ENCRYPTED_NAME_OFFSET = 0x40;

    // Key offset: 0x7FF65DD7D0B0 - 0x7FF653270000 = 0xAB0D0B0
    constexpr uint64_t PROPERTY_KEY_RVA = 0xAB0D0B0;

    // PSHUFLW shuffle mask
    constexpr uint8_t SHUFFLE_MASK = 147;  // 0x93
}

//-----------------------------------------------------------------------------
// GEngine/World Access (from the obfuscated code)
//-----------------------------------------------------------------------------

namespace GEngineAccess {
    // The lookup table base offset (byte_DD63F20 in IDA)
    // This is used for the obfuscated World pointer access
    constexpr uint64_t LOOKUP_TABLE_RVA = 0xDD63F20;

    // Constants used in the hash computation
    constexpr uint32_t HASH_PRIME = 16777619u;
    constexpr uint32_t HASH_CONSTANT = 222559660u;  // 0x0D48E1EC
}

//-----------------------------------------------------------------------------
// Visibility Check Offsets (Build CL-1012163)
//-----------------------------------------------------------------------------
// Formula: (UWorld->Time (0x1A0) - Actor->IsRenderedTime (0x1C8)) < 0.06f

namespace VisibilityCheck {
    // UWorld time offset
    constexpr int WORLD_TIME = 0x1A0;               // UWorld->Time

    // Actor last render time offset
    constexpr int ACTOR_LAST_RENDER_TIME = 0x1C8;   // Actor->IsRenderedTime

    // Threshold for visibility (60ms)
    constexpr float VISIBILITY_THRESHOLD = 0.06f;
}

//-----------------------------------------------------------------------------
// Loot/Container Offsets
//-----------------------------------------------------------------------------

namespace Loot {
    // SimpleLoot actor offsets
    constexpr int ITEM_CONTAINER_COMPONENT = 0x468;
    constexpr int LOOT_STATE_MACHINE_COMPONENT = 0x478;
    constexpr int LOOT_TYPE = 0x480;  // FGameplayTag

    // LootInteractionComponent (from container actor)
    constexpr int LOOT_INTERACTION_COMPONENT = 0xB58;

    // bHasBeenOpened flag (from LootInteractionComponent)
    constexpr int HAS_BEEN_OPENED = 0x810;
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
    // Match hunchclient's is_valid_ptr: 0x10000 < p < 0x800000000000
    return ptr > 0x10000ULL && ptr < 0x800000000000ULL;
}

//-----------------------------------------------------------------------------
// Hunchclient-Derived Constants (Jan 2026)
//-----------------------------------------------------------------------------
// These are from the hunchclient v2 ESP tool

namespace HunchClient {
    // VTable addresses for actor type identification (absolute addresses)
    // These need BASE subtraction to get RVA
    constexpr uint64_t VT_CONTAINER = 0x14bcc2a30;    // Updated Jan 20 (was 0x14bca5070)
    constexpr uint64_t VT_GROUND_LOOT = 0x14b487400;  // Updated Jan 20 (was 0x14bc6bed0)
    constexpr uint64_t VT_SHOOTING_BOT = 0x14b1338f0;
    constexpr uint64_t VT_PLAYER = 0x14bde8a30;       // Updated Jan 20 (was 0x14bdca500)

    // EActorType identifiers (from ClassDefaultObject)
    constexpr uint32_t EACTOR_SPAWN = 0x011F0000;
    constexpr uint32_t EACTOR_PLAYER = 0x010E0000;
    constexpr uint32_t EACTOR_CHEST = 0x00080000;
    constexpr uint32_t EACTOR_ARC_WASP = 0x000A0000;
    constexpr uint32_t EACTOR_LOOT = 0x000C0000;
    constexpr uint32_t EACTOR_TARGET = 0x010A0000;

    // FName decrypt (simpler method using rol64)
    // decrypt_fname_index: rol64(index, 46) ^ xor_key_low, then rol64(result, 21)
    constexpr uint64_t FNAME_XOR_KEY_RVA = 0xA9BCDA0;

    // Bone array decrypt key location
    constexpr uint64_t BONE_KEY_RVA = 0xA98E900;

    // Bone array mesh offsets
    constexpr int MESH_BONE_ENCRYPTED = 0x7C0;
    constexpr int MESH_BONE_OFFSET_VAL = 0x808;  // 0x7F8 + 0x10
    constexpr int BONE_FINAL_OFFSET = 0xD0;

    // Actor offsets used by hunchclient
    constexpr int ACTOR_ROOT_COMPONENT = 0x1A8;  // Note: different from Actor::ROOT_COMPONENT
    constexpr int ACTOR_MESH_COMPONENT = 0x428;  // Jan 20

    // Health component offsets - Jan 20, 2026
    constexpr int HEALTH_ARMOR = 0x150;   // was 0x140
    constexpr int HEALTH_MAX = 0x308;     // was 0x2F8
    constexpr int HEALTH_CACHED = 0x668;  // was 0x658
}

//-----------------------------------------------------------------------------
// FName Index Decrypt (hunchclient method)
//-----------------------------------------------------------------------------
// Simpler than full FName::ToString decrypt - just decrypts the index
// Python: v = rol64(fname_index, 46); v ^= xor_key_low; v = rol64(v, 21)

namespace FNameIndexDecrypt {
    constexpr uint64_t XOR_KEY_RVA = 0xA9BCDA0;
    constexpr int ROT1 = 46;  // First rotation
    constexpr int ROT2 = 21;  // Second rotation after XOR
}

} // namespace ArcOffsets

#endif // ARC_OFFSETS_H
