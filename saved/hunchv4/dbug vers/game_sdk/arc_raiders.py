"""
Arc Raiders Game SDK - traverse UWorld, Level, Actors, health, bones.
Uses any memory reader with read_memory(addr, size) -> bytes.
"""
import struct
import math
from .offsets import (
    load_offsets,
    EACTOR_PLAYER,
    EACTOR_CHEST,
    EACTOR_ARC_WASP,
    EACTOR_LOOT,
    EACTOR_TARGET,
    BONE_PARENTS,
    BONE_READ_INDICES,
)
from .objects import ActorInfo, HealthInfo, WorldState, ViewState, LocalPlayerInfo


def _shufflelo_epi16(data_lo, imm8):
    words = [(data_lo >> (i * 16)) & 0xFFFF for i in range(4)]
    return (
        words[(imm8 >> 0) & 3]
        | (words[(imm8 >> 2) & 3] << 16)
        | (words[(imm8 >> 4) & 3] << 32)
        | (words[(imm8 >> 6) & 3] << 48)
    ) & 0xFFFFFFFFFFFFFFFF


class ArcRaidersGame:
    """
    Arc Raiders memory layout API.
    Reader: object with read_memory(addr, size) -> bytes (e.g. ArcMemClient).
    """

    def __init__(self, reader, base=None, offsets_path=None, use_steam_gi_decrypt=False):
        self.reader = reader
        self._off = load_offsets(offsets_path)
        self._base = base if base is not None else self._off["BASE"]
        self._use_steam_gi = use_steam_gi_decrypt

    @property
    def base(self):
        return self._base

    def _u64(self, addr):
        d = self.reader.read_memory(addr, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else 0

    def _u32(self, addr):
        d = self.reader.read_memory(addr, 4)
        return struct.unpack("<I", d)[0] if d and len(d) == 4 else 0

    def _f64(self, addr):
        d = self.reader.read_memory(addr, 8)
        return struct.unpack("<d", d)[0] if d and len(d) == 8 else 0.0

    @staticmethod
    def is_valid_ptr(p):
        return p is not None and 0x10000 < p < 0x800000000000

    # ---------- World / Level / Actors ----------

    def get_uworld(self):
        """UWorld pointer from GWorld (BASE + UWORLD_PTR_BASE_OFF)."""
        ptr_base = self._u64(self._base + self._off["UWORLD_PTR_BASE_OFF"])
        if not self.is_valid_ptr(ptr_base):
            return 0
        return self._u64(ptr_base)

    def get_level(self, uworld):
        """PersistentLevel from UWorld."""
        if not self.is_valid_ptr(uworld):
            return 0
        return self._u64(uworld + self._off["PERSISTENT_LEVEL_OFF"])

    def get_actor_cluster(self, level):
        """Actor cluster (LevelActorContainer) from Level."""
        if not self.is_valid_ptr(level):
            return 0
        return self._u64(level + self._off["LEVEL_ACTOR_CLUSTER_OFF"])

    def get_actors(self, cluster, max_count=5000):
        """List of actor pointers from cluster. Returns (actors_list, count)."""
        if not self.is_valid_ptr(cluster):
            return [], 0
        off = self._off["LEVEL_ACTOR_CONTAINER_ACTORS_OFF"]
        data_ptr = self._u64(cluster + off)
        count = self._u32(cluster + off + 8)
        if not self.is_valid_ptr(data_ptr) or count <= 0 or count > 50000:
            return [], 0
        count = min(count, max_count)
        buf = self.reader.read_memory(data_ptr, count * 8)
        if not buf or len(buf) < count * 8:
            return [], 0
        actors = list(struct.unpack("<" + "Q" * count, buf[: count * 8]))
        return [a for a in actors if self.is_valid_ptr(a)], count

    def get_actor_position(self, actor):
        """World position (x, y, z) from actor RootComponent -> RelativeLocation."""
        if not self.is_valid_ptr(actor):
            return None
        root = self._u64(actor + self._off["ROOT_COMPONENT_OFF"])
        if not self.is_valid_ptr(root):
            return None
        pos_off = self._off["POS_OFF"]
        data = self.reader.read_memory(root + pos_off, 24)
        if not data or len(data) < 24:
            return None
        return struct.unpack("<3d", data)

    def get_actor_type(self, actor):
        """Actor type ID from ClassDefaultObject (FName). Returns int or None."""
        if not self.is_valid_ptr(actor):
            return None
        cdo = self._u32(actor + self._off["CLASS_DEFAULT_OBJECT_OFF"])
        return cdo & 0xFFFF0000  # match EACTOR_* mask

    def get_actor_type_name(self, actor):
        """Human-readable type: 'player', 'bot', 'chest', 'loot', 'target', or hex."""
        t = self.get_actor_type(actor)
        if t is None:
            return None
        if t == EACTOR_PLAYER:
            return "player"
        if t == EACTOR_ARC_WASP:
            return "bot"
        if t == EACTOR_CHEST:
            return "chest"
        if t == EACTOR_LOOT:
            return "loot"
        if t == EACTOR_TARGET:
            return "target"
        return hex(t)

    def get_actor_health(self, actor):
        """
        (current_health, max_health, armor, max_armor) or None.
        Uses HealthComponent + ARMOR_OFF / CACHED_HEALTH_OFF.
        """
        if not self.is_valid_ptr(actor):
            return None
        health_comp = self._u64(actor + self._off["HEALTH_COMPONENT_OFF"])
        if not self.is_valid_ptr(health_comp):
            return None
        base_off = self._off["ARMOR_OFF"]
        data = self.reader.read_memory(health_comp + base_off, 0x520)
        if not data or len(data) < 0x520:
            return None
        armor = struct.unpack_from("<d", data, 0)[0]
        if not (0 <= armor < 10000):
            armor = struct.unpack_from("<f", data, 0)[0]
        max_armor = struct.unpack_from("<d", data, 0x8)[0]
        if not (0 <= max_armor < 10000):
            max_armor = struct.unpack_from("<f", data, 0x8)[0]
        max_health = struct.unpack_from("<d", data, 0x1B8)[0]
        if not (0 < max_health < 10000):
            max_health = struct.unpack_from("<f", data, 0x1B8)[0]
        current = struct.unpack_from("<d", data, 0x518)[0]
        if not (0 <= current < 10000):
            current = struct.unpack_from("<f", data, 0x518)[0]
        if not (math.isfinite(max_health) and math.isfinite(current) and math.isfinite(armor)):
            return None
        if 0 < max_health < 10000:
            return (current, max_health, armor, max_armor)
        return None

    def get_game_instance(self, uworld):
        """GameInstance from UWorld (Steam or original decrypt)."""
        if not self.is_valid_ptr(uworld):
            return 0
        if self._use_steam_gi:
            tmp = self.reader.read_memory(uworld + 0x2F0, 16)
            if not tmp or len(tmp) < 16:
                return 0
            v2_lo = struct.unpack("<Q", tmp[:8])[0]
            v2_lo = _shufflelo_epi16(v2_lo, 0x72)
            rotated = 0
            for i in range(4):
                val = (v2_lo >> (i * 16)) & 0xFFFF
                rot = ((val << 15) | (val >> 1)) & 0xFFFF
                rotated |= rot << (i * 16)
            v6 = rotated ^ 0x57FB9B9616B40176
            return uworld if v6 == 0 else v6
        tmp1 = self.reader.read_memory(uworld + 0x2C0, 16)
        tmp2 = self.reader.read_memory(self._base + 0xAFBEF70, 16)
        if not tmp1 or not tmp2 or len(tmp1) != 16 or len(tmp2) != 16:
            return 0
        out = bytearray(16)
        for i in range(16):
            m = tmp2[i] & 0xFF
            if m & 0x80:
                out[i] = 0
            else:
                out[i] = tmp1[m & 0x0F] & 0xFF
        v6_lo = struct.unpack("<Q", bytes(out[:8]))[0]
        rotated = 0
        for i in range(4):
            val = (v6_lo >> (i * 16)) & 0xFFFF
            rot = ((val << 5) | (val >> 11)) & 0xFFFF
            rotated |= rot << (i * 16)
        if rotated == 0x9F737271C0F041C4:
            return uworld
        return rotated ^ 0x9F737271C0F041C4

    def get_local_player_pawn(self, uworld):
        """Local player pawn (ViewTarget) via GameInstance -> LocalPlayers -> PlayerController."""
        gi = self.get_game_instance(uworld)
        if not self.is_valid_ptr(gi):
            return 0
        lp_array = self._u64(gi + self._off["LOCAL_PLAYERS_OFF"])
        if not self.is_valid_ptr(lp_array):
            return 0
        lp = self._u64(lp_array)
        if not self.is_valid_ptr(lp):
            return 0
        pc = self._u64(lp + self._off["PLAYER_CONTROLLER_OFF"])
        if not self.is_valid_ptr(pc):
            return 0
        return self._u64(pc + self._off["VIEW_TARGET_OFF"])

    def get_view_projection_matrix(self, uworld):
        """4x4 view-projection matrix (16 floats/doubles, row-major). Returns tuple of 16 floats."""
        if not self.is_valid_ptr(uworld):
            return None
        arr_ptr = self._u64(uworld + self._off["CACHED_VIEW_INFO_OFF"])
        if not self.is_valid_ptr(arr_ptr):
            return None
        data = self.reader.read_memory(arr_ptr, 128)
        if not data or len(data) != 128:
            return None
        return struct.unpack("<16d", data)

    @staticmethod
    def world_to_screen(world_pos, vp_matrix, screen_w=1920, screen_h=1080):
        """Project (x,y,z) to (screen_x, screen_y) or None if behind camera."""
        if not vp_matrix or len(vp_matrix) != 16:
            return None
        x, y, z = world_pos
        m = vp_matrix
        clip_x = m[0] * x + m[4] * y + m[8] * z + m[12]
        clip_y = m[1] * x + m[5] * y + m[9] * z + m[13]
        clip_z = m[2] * x + m[6] * y + m[10] * z + m[14]
        clip_w = m[3] * x + m[7] * y + m[11] * z + m[15]
        if clip_w <= 0.0:
            return None
        rhw = 1.0 / clip_w
        ndc_x = clip_x * rhw
        ndc_y = clip_y * rhw
        sx = (ndc_x + 1.0) * 0.5 * screen_w
        sy = (1.0 - ndc_y) * 0.5 * screen_h
        return (sx, sy)

    def _decrypt_bone_array(self, mesh):
        """Bone array pointer and count from mesh (encrypted at BONE_ENCRYPTED_OFF)."""
        data = self.reader.read_memory(mesh + self._off["BONE_ENCRYPTED_OFF"], 16)
        if not data or len(data) < 16:
            return 0, 0
        enc_lo, enc_hi = struct.unpack("<QQ", data)
        words = [
            (enc_lo >> 0) & 0xFFFF,
            (enc_lo >> 16) & 0xFFFF,
            (enc_lo >> 32) & 0xFFFF,
            (enc_lo >> 48) & 0xFFFF,
        ]
        imm = 0x8D
        shuf1_lo = (
            words[(imm >> 0) & 3]
            | (words[(imm >> 2) & 3] << 16)
            | (words[(imm >> 4) & 3] << 32)
            | (words[(imm >> 6) & 3] << 48)
        )
        rot_lo = ((shuf1_lo << 46) | (shuf1_lo >> 18)) & 0xFFFFFFFFFFFFFFFF
        rot_hi = ((enc_hi << 46) | (enc_hi >> 18)) & 0xFFFFFFFFFFFFFFFF
        words = [
            (rot_lo >> 0) & 0xFFFF,
            (rot_lo >> 16) & 0xFFFF,
            (rot_lo >> 32) & 0xFFFF,
            (rot_lo >> 48) & 0xFFFF,
        ]
        imm = 0x4B
        shuf2_lo = (
            words[(imm >> 0) & 3]
            | (words[(imm >> 2) & 3] << 16)
            | (words[(imm >> 4) & 3] << 32)
            | (words[(imm >> 6) & 3] << 48)
        )
        base_ptr = shuf2_lo
        lod_data = self.reader.read_memory(mesh + self._off["BONE_LOD_IDX_OFF"], 4)
        lod_idx = struct.unpack("<i", lod_data)[0] if lod_data and len(lod_data) == 4 else 0
        tarray_addr = base_ptr + (16 * lod_idx) + 0xC0
        bone_array = self._u64(tarray_addr)
        if bone_array == 0:
            other_idx = 1 if lod_idx == 0 else 0
            tarray_addr = base_ptr + (16 * other_idx) + 0xC0
            bone_array = self._u64(tarray_addr)
        bone_count = self._u32(tarray_addr + 8) if self.is_valid_ptr(bone_array) else 0
        return bone_array, bone_count

    def get_actor_mesh(self, actor, mesh_offsets=None):
        """Resolve mesh component (SkeletalMeshComponent or EmbarkMesh)."""
        if mesh_offsets is None:
            mesh_offsets = [
                self._off["MESH_COMPONENT_OFF"],
                self._off["EMBARK_MESH_OFF"],
                0x438,
                0x440,
                0x448,
            ]
        for off in mesh_offsets:
            candidate = self._u64(actor + off)
            if self.is_valid_ptr(candidate) and candidate > 0x200000000:
                test = self.reader.read_memory(candidate + self._off["COMPONENT_TO_WORLD_OFF"], 8)
                if test and len(test) == 8:
                    return candidate
        return 0

    def get_actor_bones(self, actor, world_positions=True):
        """
        Bone transforms for actor. If world_positions=True, returns dict bone_index -> (x,y,z).
        Otherwise dict bone_index -> {'rot': (x,y,z,w), 'trans': (x,y,z)}.
        """
        mesh = self.get_actor_mesh(actor)
        if not self.is_valid_ptr(mesh):
            return None
        c2w = self.reader.read_memory(mesh + self._off["COMPONENT_TO_WORLD_OFF"], 64)
        if not c2w or len(c2w) < 64:
            return None
        c2w_rot = struct.unpack_from("<4d", c2w, 0)
        c2w_trans = struct.unpack_from("<3d", c2w, 32)
        bone_ptr, bone_count = self._decrypt_bone_array(mesh)
        if not self.is_valid_ptr(bone_ptr) or bone_count < 8 or bone_count > 300:
            return None
        needed = max(BONE_READ_INDICES) + 1
        max_bone = min(bone_count, needed)
        bone_data = self.reader.read_memory(bone_ptr, max_bone * 96)
        if not bone_data or len(bone_data) < max_bone * 96:
            return None

        def quat_rotate_vector(q, v):
            x, y, z, w = q
            vx, vy, vz = v
            tx = 2 * (y * vz - z * vy)
            ty = 2 * (z * vx - x * vz)
            tz = 2 * (x * vy - y * vx)
            return (
                vx + w * tx + y * tz - z * ty,
                vy + w * ty + z * tx - x * tz,
                vz + w * tz + x * ty - y * tx,
            )

        def quat_multiply(q1, q2):
            x1, y1, z1, w1 = q1
            x2, y2, z2, w2 = q2
            return (
                w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
                w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            )

        bones = {}
        for idx in BONE_READ_INDICES:
            if idx >= max_bone:
                continue
            base = idx * 96
            rot = struct.unpack_from("<4d", bone_data, base)
            trans = struct.unpack_from("<3d", bone_data, base + 32)
            bones[idx] = {"rot": rot, "trans": trans}

        comp_space = {}

        def get_comp_space(idx):
            if idx in comp_space:
                return comp_space[idx]
            if idx not in bones:
                return ((0, 0, 0, 1), (0, 0, 0))
            bone = bones[idx]
            parent_idx = BONE_PARENTS.get(idx, -1)
            if parent_idx < 0:
                comp_space[idx] = (bone["rot"], bone["trans"])
                return comp_space[idx]
            p_rot, p_trans = get_comp_space(parent_idx)
            rotated = quat_rotate_vector(p_rot, bone["trans"])
            world_rot = quat_multiply(p_rot, bone["rot"])
            world_trans = (
                p_trans[0] + rotated[0],
                p_trans[1] + rotated[1],
                p_trans[2] + rotated[2],
            )
            comp_space[idx] = (world_rot, world_trans)
            return comp_space[idx]

        for idx in BONE_READ_INDICES:
            if idx not in bones:
                continue
            get_comp_space(idx)

        c2w_rot, c2w_trans = c2w_rot, c2w_trans
        out = {}
        for idx in BONE_READ_INDICES:
            if idx not in comp_space:
                continue
            r, t = comp_space[idx]
            world_t = (
                c2w_trans[0] + quat_rotate_vector(c2w_rot, t)[0],
                c2w_trans[1] + quat_rotate_vector(c2w_rot, t)[1],
                c2w_trans[2] + quat_rotate_vector(c2w_rot, t)[2],
            )
            if world_positions:
                out[idx] = world_t
            else:
                world_r = quat_multiply(c2w_rot, r)
                out[idx] = {"rot": world_r, "trans": world_t}
        return out

    def get_player_name(self, player_state):
        """Decode player name from PlayerState (pointer from Pawn + PLAYER_STATE_OFF)."""
        if not self.is_valid_ptr(player_state):
            return ""
        length = self._u32(player_state + self._off["PLAYER_NAME_LENGTH_OFF"])
        buf_ptr = self._u64(player_state + self._off["PLAYER_NAME_PRIVATE_OFF"])
        if not self.is_valid_ptr(buf_ptr) or length <= 0 or length > 512:
            return ""
        raw = self.reader.read_memory(buf_ptr, length * 2)
        if not raw or len(raw) < length * 2:
            return ""
        wchars = list(struct.unpack("<" + "H" * length, raw[: length * 2]))
        out = []
        for c in wchars:
            if c == 0:
                break
            out.append(chr(c) if c <= 0x7F else "?")
        return "".join(out)

    # ---------- Helpers pour ESP (retournent des objets typés) ----------

    def get_actor_info(self, actor, include_bones=True):
        """
        Retourne un ActorInfo avec position, type, santé, bones (si joueur/bot), nom (si joueur).
        Idéal pour une boucle ESP : une seule structure à dessiner.
        """
        if not self.is_valid_ptr(actor):
            return None
        type_id = self.get_actor_type(actor)
        type_name = self.get_actor_type_name(actor)
        position = self.get_actor_position(actor)
        health_raw = self.get_actor_health(actor)
        health = HealthInfo(*health_raw) if health_raw else None
        bones = None
        player_name = ""
        if include_bones and type_id in (EACTOR_PLAYER, EACTOR_ARC_WASP):
            bones = self.get_actor_bones(actor, world_positions=True)
        if type_id == EACTOR_PLAYER:
            ps = self._u64(actor + self._off["PLAYER_STATE_OFF"])
            if self.is_valid_ptr(ps):
                player_name = self.get_player_name(ps)
        return ActorInfo(
            ptr=actor,
            type_id=type_id or 0,
            type_name=type_name or "unknown",
            position=position,
            health=health,
            bones=bones,
            player_name=player_name,
        )

    def get_world_state(self, screen_w=1920, screen_h=1080, max_actors=5000):
        """
        Snapshot complet du monde pour une frame : UWorld, Level, tous les acteurs
        en ActorInfo, joueur local, matrice view-projection. Utilise ça pour
        alimenter ton ESP en une seule lecture.
        """
        uworld = self.get_uworld()
        if not self.is_valid_ptr(uworld):
            return WorldState(uworld_ptr=0, level_ptr=0)
        level = self.get_level(uworld)
        cluster = self.get_actor_cluster(level)
        actors_ptr_list, _ = self.get_actors(cluster, max_count=max_actors)
        actors = []
        for ptr in actors_ptr_list:
            info = self.get_actor_info(ptr, include_bones=True)
            if info and info.position:
                actors.append(info)
        vp = self.get_view_projection_matrix(uworld)
        view = ViewState(vp, screen_w, screen_h) if vp else None
        local_player = None
        pawn = self.get_local_player_pawn(uworld)
        if self.is_valid_ptr(pawn):
            pos = self.get_actor_position(pawn)
            health_raw = self.get_actor_health(pawn)
            hp = HealthInfo(*health_raw) if health_raw else None
            local_player = LocalPlayerInfo(position=pos, health=hp, pawn_ptr=pawn)
        return WorldState(
            uworld_ptr=uworld,
            level_ptr=level,
            actors=actors,
            local_player=local_player,
            view=view,
        )
