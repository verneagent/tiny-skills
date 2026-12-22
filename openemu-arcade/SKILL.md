---
name: openemu-arcade
description: Add arcade games to OpenEmu on the CI Mac mini minici32g — locate a MAME romset on archive.org, download it through the mini's Surge proxy (China network), import into OpenEmu, and verify the library entry. Use when the user asks to install/add/download an arcade game to OpenEmu (e.g. "三国战纪装一个", "add Metal Slug to OpenEmu", "圆桌骑士来一个"), or asks why an imported arcade game won't open.
allowed-tools: Bash, Read
---

# openemu-arcade

Install arcade games into **OpenEmu** on the CI Mac mini **minici32g** (user `sharedmini`). Handles the full flow: Chinese/common name → MAME romset short name → locate on archive.org → download via the mini's Surge proxy → `open -a OpenEmu` import → verify in the library DB.

## Fixed facts (do not re-discover)

- Remote host: `ssh minici32g-sm`. It goes over a public relay, so from the caller's sandbox you MUST run SSH with `dangerouslyDisableSandbox: true`. Add `-o ConnectTimeout=15`; relay hiccups are transient — admit the failure, then reconnect.
- OpenEmu MAME core = **0.250**. ROMs must match this version.
- ROM source: archive.org item **`mame-0.250-roms-split_202212`** (split set, individual per-game zips). The `mame0250` item is torrent-only — do NOT use it.
- The mini is on a China office LAN; archive.org/myrient are blocked on direct connect. **Must** use the mini's Surge HTTP proxy `http://127.0.0.1:6152` (SOCKS `6153`). Download nodes `*.us.archive.org` / `dn*.ca.archive.org` often RST during TLS — the retry+resume loop in the script handles it.
- Import lands the zip in `~/Library/Application Support/OpenEmu/Game Library/roms/Arcade/` and writes `Library.storedata` (Core Data).
- BIOS already present on the mini: `neogeo.zip` (Neo-Geo), `qsound.zip`/`qsound_hle.zip` (CPS-1.5), `awbios.zip` (Atomiswave), `pgm.zip` (PGM), `stvbios`.

## Usage

The workhorse script `scripts/openemu_add.sh` runs **on the mini**. Copy it over and run, or paste inline.

```bash
# copy script to the mini once
scp scripts/openemu_add.sh minici32g-sm:/tmp/openemu_add.sh   # (dangerouslyDisableSandbox)

# find the romset short name for a keyword (searches the split-set file list)
ssh minici32g-sm 'bash /tmp/openemu_add.sh --find wof'

# add one or more games by romset short name (parent). Clones need their parent too.
ssh minici32g-sm 'bash /tmp/openemu_add.sh knights punisher rtype'
```

The script per romset: skips if already imported; else downloads (retry+resume via proxy), verifies the zip, triggers `open -a OpenEmu`, then queries `Library.storedata` and prints the resolved title. A blank title still means success (OpenEmu resolves metadata lazily / shows the filename).

## Name → romset resolution

If the user gives a Chinese/English game name, map it to the MAME short name. Common ones (verified in 0.250 split):

| 名称 | romset | 备注 |
|---|---|---|
| 三国战纪 / 风云再起 / 超级英雄 / 三国战纪2 | kov / kovplus / kovsh / kov2 | PGM |
| 吞食天地 | dynwar | |
| 吞食天地2·赤壁之战 | wof (World) / wofch (中文) / wofj (日) | clone 需 parent wof |
| 恐龙快打 | dino | CPS-1 |
| 名将 | captcomm | |
| 快打旋风 | ffight | |
| 圆桌骑士 | knights | |
| 惩罚者 | punisher | CPS-1.5, qsound |
| 异形大战铁血战士 | avsp | CPS-2 |
| 侍魂 1/2/3/4/5 | samsho / samsho2 / samsho3 / samsho4 / samsho5 | Neo-Geo |
| 铁钩船长 | hook | Irem M92 |
| 战国之刃 | tengai | Psikyo |
| 打击者1945 | s1945 | Psikyo |
| 异形战机 | rtype | Irem, R-Type |
| 摔跤王 | wwfwfest | WWF WrestleFest |
| 快打摔跤 / Slam Masters | slammast | |

If unknown, use `--find <keyword>` on filenames, or web-search the Chinese name → English title → MAME short name, then confirm the romset exists in the split set before downloading.

## Hardware red line — what OpenEmu CANNOT run

OpenEmu's MAME core only drives **2D boards** (Neo-Geo, CPS-1/2/3, PGM, Irem M92, Psikyo, Konami/Capcom belt-scrollers). It **silently fails to open** (no crash report) games needing 3D/special hardware:

- **Sega Model 2** → Daytona USA (`daytona`), Sega Rally (`srallyc`)
- **Atomiswave / Naomi** (SH-4) → Metal Slug 6 (`mslug6`, romset `ax3001*`)
- Sega Model 3, the 3D parts of CPS-3, etc.

The rom being present/complete does NOT mean it's playable. For these, tell the user OpenEmu can't run them: Model 2 needs `m2emulator`; Atomiswave/Naomi needs **Flycast** (+ awbios). OpenEmu does not support third-party libretro cores, so it cannot be fixed inside OpenEmu.
