#!/usr/bin/env python3
"""
extract_adpcm.py - Decodes NEC PC Engine CD (OKI MSM5205 4-bit ADPCM) streams
from Track 02 sectors into standard 16-bit PCM WAV files.
"""

import os
import sys
import wave

sys.path.insert(0, os.path.dirname(__file__))
from config import ORIG_TRACK2
import cd_mode1

# Standard OKI MSM5205 4-bit ADPCM tables (high nibble first on PCE-CD)
INDEX_SHIFT = [-1, -1, -1, -1, 2, 4, 6, 8]
STEP_SIZE = [
    16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66,
    73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307,
    337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552
]


def decode_msm5205(raw: bytes) -> bytes:
    """Decode OKI MSM5205 4-bit ADPCM bytes (high nibble first) -> 16-bit signed LE PCM."""
    signal = 0
    step_idx = 0
    out = bytearray(len(raw) * 4)
    pos = 0
    step_tbl = STEP_SIZE
    idx_tbl = INDEX_SHIFT
    for b in raw:
        for nib in ((b >> 4) & 0x0F, b & 0x0F):
            step = step_tbl[step_idx]
            diff = step >> 3
            if nib & 1:
                diff += step >> 2
            if nib & 2:
                diff += step >> 1
            if nib & 4:
                diff += step
            if nib & 8:
                signal -= diff
                if signal < -2048:
                    signal = -2048
            else:
                signal += diff
                if signal > 2047:
                    signal = 2047
            step_idx += idx_tbl[nib & 7]
            if step_idx < 0:
                step_idx = 0
            elif step_idx > 48:
                step_idx = 48
            pcm = signal << 4
            out[pos] = pcm & 0xFF
            out[pos + 1] = (pcm >> 8) & 0xFF
            pos += 2
    return bytes(out)


def extract_stream_to_wav(abs_sec: int, num_secs: int, rate_hz: int, out_wav: str, track2_path: str = ORIG_TRACK2) -> float:
    os.makedirs(os.path.dirname(out_wav), exist_ok=True)
    raw = bytearray()
    with open(track2_path, "rb") as f:
        for s in range(abs_sec, abs_sec + num_secs):
            raw.extend(cd_mode1.read_user_sector(f, s))
    pcm = decode_msm5205(bytes(raw))
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate_hz)
        wf.writeframes(pcm)
    dur = (len(pcm) // 2) / float(rate_hz)
    return dur


if __name__ == "__main__":
    # Opening: Intro Parts 1, 2, 3 (all _dh=$0E -> 32087.5/(16-14) = 16044 Hz)
    streams = [
        ("opening_intro_p1", 43097, 109, 16044),
        ("opening_intro_p2", 43206, 269, 16044),
        ("opening_intro_p3", 43475, 160, 16044),
        ("prologue", 34063, 299, 16044),
        ("tao_intro_p1", 34362, 151, 16044),
        ("tao_intro_p2", 34513, 270, 16044),
        ("tao_ev1", 25980, 105, 16044),
        ("tao_ev2", 26085, 110, 16044),
        ("tao_vic_p1", 34783, 122, 16044),
        ("tao_vic_p2", 34905, 88, 16044),
        ("tao_vic_p3", 34993, 62, 16044),
        ("tien1_intro_p1", 35055, 250, 16044),
        ("tien1_intro_p2", 35305, 118, 16044),
        ("tien1_ev1", 26195, 95, 16044),
        ("tien1_vic_p1", 26290, 78, 16044),
        ("tien1_vic_p2", 26368, 47, 16044),
        ("tien1_vic_p3", 35423, 104, 16044),
        ("tien1_vic_p4", 35527, 202, 16044),
        ("daimao1_intro_p1", 35729, 207, 16044),
        ("daimao1_intro_p2", 35936, 147, 16044),
        ("daimao1_ev1", 26415, 132, 16044),
        ("daimao2_intro_p1", 36083, 137, 16044),
        ("daimao2_intro_p2", 36220, 280, 16044),
        ("daimao2_intro_p3", 36500, 150, 16044),
        ("daimao2_ev1", 26547, 208, 16044),
        ("daimao2_ev2", 26755, 111, 16044),
        ("daimao2_ev3", 26866, 76, 16044),
        ("daimao2_vic", 36650, 249, 16044),
        ("vegeta_intro_p1", 38150, 166, 16044),
        ("vegeta_intro_p2", 38316, 177, 16044),
        ("vegeta_intro_p3", 38493, 252, 16044),
        ("vegeta_ev1", 27953, 214, 16044),
        ("vegeta_ev2", 28167, 116, 16044),
        ("vegeta_vic_p1", 28283, 117, 16044),
        ("vegeta_vic_p2", 28400, 105, 16044),
        ("vegeta_vic_p3", 38745, 87, 16044),
        ("vegeta_vic_p4", 38832, 156, 16044),
        ("vegeta_vic_p5", 38988, 103, 16044),
        ("budokai23_intro_p1", 36899, 130, 16044),
        ("budokai23_intro_p2", 37029, 247, 16044),
        ("budokai23_intro_p3", 37276, 201, 16044),
        ("budokai23_intro_p4", 37477, 88, 16044),
        ("tien2_ev1", 26942, 80, 16044),
        ("tien2_ev2", 27022, 310, 16044),
        ("piccolojr_intro_p1", 37565, 93, 16044),
        ("piccolojr_intro_p2", 37658, 172, 16044),
        ("piccolojr_ev1", 27332, 343, 16044),
        ("piccolojr_ev2", 27675, 96, 16044),
        ("piccolojr_ev3", 27771, 182, 16044),
        ("budokai23_vic", 37830, 320, 16044),
        ("namek_freeza_intro_p1", 39091, 192, 16044),
        ("namek_freeza_intro_p2", 39283, 129, 16044),
        ("namek_freeza_intro_p3", 39412, 112, 16044),
        ("namek_freeza_intro_p4", 39524, 139, 16044),
        ("namek_freeza_intro_p5", 39663, 318, 16044),
        ("namek_freeza_air_ev_p1", 28505, 73, 16044),
        ("namek_freeza_air_ev_p2", 28578, 203, 16044),
        ("namek_freeza_ground_ev", 28781, 434, 16044),
        ("namek_super_saiyan_p1", 29215, 206, 16044),
        ("namek_super_saiyan_p2", 39981, 196, 16044),
        ("namek_super_saiyan_p3", 40177, 168, 16044),
        ("namek_ss_goku_vs_freeza_1", 29421, 97, 16044),
        ("namek_ss_goku_vs_freeza_2", 29518, 100, 16044),
        ("namek_ss_goku_vs_freeza_3", 29618, 141, 16044),
        ("namek_ss_goku_vs_freeza_4", 29759, 251, 16044),
        ("namek_vic", 40345, 146, 16044),
        ("cellgames_intro_p1", 40491, 100, 16044),
        ("cellgames_intro_p2", 40591, 297, 16044),
        ("cellgames_intro_p3", 40888, 122, 16044),
        ("cellgames_intro_p4", 41010, 171, 16044),
        ("cellgames_ev1", 30010, 194, 16044),
        ("cellgames_ev2", 30204, 214, 16044),
        ("cellgames_ev3", 41181, 244, 16044),
        ("cellgames_ev4", 30418, 384, 16044),
        ("cellgames_ev5_p1", 30802, 241, 16044),
        ("cellgames_ev5_p2", 31043, 258, 16044),
        ("cellgames_ev6", 31301, 127, 16044),
        ("cellgames_gohan_ss2_p1", 31428, 212, 16044),
        ("cellgames_gohan_ss2_p2", 41425, 73, 16044),
        ("cellgames_gohan_ss2_p3", 41498, 129, 16044),
        ("cellgames_gohan_ss2_p4", 41627, 121, 16044),
        ("cellgames_gohan_ss2_p5", 41748, 69, 16044),
        ("ending_p1", 31640, 31, 16044),
        ("ending_p2", 31671, 286, 16044),
        ("ending_p3", 41817, 165, 16044),
        ("ending_p4", 41982, 89, 16044),
        ("ending_p5", 43635, 301, 16044),
        ("defeat_tao", 42071, 105, 16044),
        ("defeat_tien1", 42176, 46, 16044),
        ("defeat_daimao1", 42326, 101, 16044),
        ("defeat_daimao2", 42427, 89, 16044),
        ("defeat_tien2", 42516, 41, 16044),
        ("defeat_piccolojr", 42557, 123, 16044),
        ("defeat_vegeta", 42222, 104, 16044),
        ("defeat_freeza1", 42680, 70, 16044),
        ("defeat_freeza_final", 42750, 88, 16044),
        ("defeat_goku_cell", 42838, 98, 16044),
        ("defeat_gohan_cell1", 42936, 72, 16044),
        ("defeat_gohan_cell2", 43008, 89, 16044),
        ("syscard_egg_1", 44115, 38, 16044),
        ("syscard_egg_2", 44082, 33, 16044),
        ("syscard_egg_3", 44049, 33, 16044),
        ("syscard_egg_4", 43936, 113, 16044),
    ]
    for name, sec, n, hz in streams:
        out_path = f"extracted/audio/{name}.wav"
        dur = extract_stream_to_wav(sec, n, hz, out_path)
        print(f"Decoded {name}: abs_sec={sec}..{sec+n-1} ({n} secs) -> {out_path} ({dur:.2f}s @ {hz}Hz)")
