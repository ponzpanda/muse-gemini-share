# Cheap Used x86 Mini PCs / Thin Clients in Japan for a 24/7 Linux Home Server — Hidden Gems (穴場機種)

Research date: 2026-12-07. Prices are Japan used-market observations from late 2026 searches (index) plus a few pages opened live; thin-client stock is lot-driven, so a price is labelled **pattern** (repeated / multiple units / multiple listings) or **single** (one listing/anecdote).

**Workload assumed for every verdict:** once per minute fetch a public price API, run a small logistic-regression calculation, write logs to SQLite/CSV (unlimited local writes wanted — this kills small eMMC), occasionally send a push notification. CPU/RAM need is tiny. Plus cron, Tailscale, Git sync, small Docker containers, LAN file sharing. **Not needed:** Windows, GPU, transcoding, NAS-scale storage, VM farms. **Must:** Debian/Ubuntu reliably 24/7, wired Gigabit Ethernet, idle target <10 W, quiet/small, used in Japan. **Budget:** ideally <¥12,000 total, stretch ¥15,000 — *total* includes AC adapter and a usable SSD.

## Summary

The workload needs almost no CPU, but it needs (1) a **replaceable SSD** (per-minute SQLite/CSV writes will wear out a soldered 8–32 GB eMMC and cannot be replaced), (2) **≥4 GB RAM** for Docker headroom, and (3) **fanless / <5–8 W idle**. That filter produces a very clear answer:

1. **HP t640 at the Akiba junk-shop price (¥3,980–4,980, Nov 2026) is the single best hidden gem found** — Ryzen Embedded R1505G, NVMe support, 2× SO-DIMM to 32 GB, fanless, ~4.2 W headless measured. At normal online prices it is scarcer in Japan, so this is a shop-lot price, not a Mercari pattern.
2. **Fujitsu FUTRO S740 is the safest, most plentiful Japan pick** — same J4105 as the Wyse 5070, fanless metal case, ¥5,000 (4 GB) / ¥8,000 (8 GB) as a repeated pattern, Fujitsu-official 5.01 W long idle, Ubuntu proven by Japanese owners. Its one trap: the stock 16–32 GB M.2 SATA module should be replaced with a 128–256 GB M.2 **SATA** (not NVMe) SSD, and RAM is 1 slot only.
3. **Dell Wyse 5070 is the best-documented globally and the better expander** (2 RAM slots, to 16–32 GB reported), ¥4,000–8,600 on Yahoo Auctions in Japan, 2.7 W headless measured — but check AC adapter and SSD inclusion, because the cheapest lots strip both.
4. Everything else is either over budget in Japan (ThinkCentre Tiny M720q/M715q, ESPRIMO Q with decent CPUs), over the power target (HP t740 at 19–20 W idle, fan), too weak / non-upgradeable (Wyse 3040, ThinkCentre M625q Thin Client, FUTRO S720/S920, BrightSign signage players), or a project rather than a purchase (Chromebox + MrChromebox).

**Raspberry Pi is not cost-competitive at all in late 2026:** after the memory-driven price rises, Switch Science (checked 2026-12-02) lists Pi 5 4 GB board-only at ¥22,990 and Pi 4 4 GB at ¥20,900 — already double the whole budget before case, PSU and SSD.

## Findings

### 1. Ranked shortlist — top hidden gems

| Rank | Model | Why | Typical Japan price (total-ready) | Search keywords (copy exactly) |
|---|---|---|---|---|
| 1 | **HP t640** | Fastest CPU per watt here, only cheap thin client with **NVMe**, 2×SO-DIMM/32 GB, fanless, 4.2 W headless | ¥3,980–4,980 **single-shop lot** (Akiba Palette Town, 24–25 Nov 2026, 4 GB/32 GB); expect more online — verify SSD size, likely needs a bigger M.2 NVMe/SATA (+¥3,000–4,000) → still ≤¥9,000 total | `HP t640` / `t640 シンクライアント` / `t640 Ryzen` |
| 2 | **Fujitsu FUTRO S740** | Plentiful in Japan, fanless, 5 W, Ubuntu proven, cheap | ¥5,000 (4 GB) – ¥8,000 (8 GB) **pattern**; 5-unit lot ¥29,000 (¥5,800 ea). Add M.2 SATA 128–256 GB if stock is 16/32 GB (+¥2,900–4,000 in PC Watch's build) | `FUTRO S740` / `富士通 FUTRO S740` / `S740 J4105` |
| 3 | **Dell Wyse 5070 (J4105, J5005 if same price)** | 2 RAM slots, best English documentation, 2.7 W headless | ¥4,000 (J5005/8 GB/64 GB, **AC missing, single**) – ¥8,600 (8 GB/256 GB, **pattern** on Aucfan); Janpara ¥9,980 with AC (2024), one blog reports a ¥3,580 clearance in Mar 2025 (**single anecdote**) | `Wyse 5070` / `DELL 5070 J4105` / `Wyse 5070 J5005` |
| 4 | **HP t630** | 4 cores, **2× M.2 SATA** (OS + data separate), 32 GB RAM — ideal if t640 lot is gone | ¥3,200 **single** (4 GB/32 GB, AC incl.); treat ¥3,000–6,000 as plausible junk-shop band, not a verified online pattern. Idle is its weakness: HP 10.9 W long idle | `HP t630` / `t630 シンクライアント` |
| 5 | **Fujitsu ESPRIMO Q558/V・B (Celeron G4900 / i3-8100T config only)** | Japan-plentiful corporate mini, socketed CPU, NVMe slot, internal PSU (no brick to lose) | ¥5,690 (i3-8100T/8 GB/240 GB, **single shop**) – ¥10,360 (i3-9100T) **pattern at low-spec end**; i5/i7 configs ¥20,000+ are not bargains. Fan + larger + idle unverified/likely >10 W — conditional only | `ESPRIMO Q558` / `Q558 i3-8100T` / `Q558 G4900` |

Honourable mention: **Dell OptiPlex 3050 Micro (G3900T/i3-6100T)** at ¥2,860–4,720 (single listings) and **Intel NUC7i3DNK** at ~¥10,500–11,000 (repeated Mercari listings) — both work, both have fans and higher idle than the top 3; buy only if a thin client cannot be found with AC + SSD included.

### 2. Dell Wyse 5070 / 3040

**Wyse 5070 — RECOMMENDED**
- CPU: Celeron J4105 or Pentium Silver J5005, both 4C/4T Gemini Lake, 10 W TDP, soldered. J5005 is ~10–15% faster; take it if price is equal.
- RAM: **2× DDR4 SO-DIMM**, official 8 GB, 16 GB confirmed and 32 GB reported (BIOS/module dependent). Japanese owner notes RAM compatibility is fussy — buy standard DDR4-2400 SO-DIMM.
- Storage: **1× M.2 2260/2280 SATA only — NVMe drives are not detected.** Some units are eMMC-only / storage-stripped (a July 2026 Akiba junk lot at ¥5,500 was explicitly storage-removed). For per-minute logging, require an M.2 SATA SSD ≥128 GB.
- LAN/USB/power: 1× GbE Realtek, USB 3 + Type-C, DisplayPort ×2–3, external 65 W-class Dell adapter (proprietary barrel — **missing AC is common on the cheapest Yahoo lots**; budget ~¥1,500–2,000 for a compatible one).
- Idle: **2.7 W headless measured** (Gough Lui, 8 GB + SATA SSD), Dell rating 4.6 W; other field reports ~6–8 W depending on peripherals. Fanless, silent.
- Linux: standard UEFI x86-64, Debian/Ubuntu/Proxmox well documented; no ChromeOS-style lock. Pitfalls: BIOS password on some off-lease units, ThinOS/Win10 IoT to wipe, RAM pickiness.
- Japan price: see shortlist. Retail "Windows 11 installed" resellers on Rakuten at ¥22,500–28,000 for the same hardware are **not** bargains — ignore them for Linux.

**Wyse 3040 — AVOID for this workload**
- Atom x5-Z8350 (Cherry Trail), **2 GB RAM soldered, 8 or 16 GB eMMC soldered, no internal SSD slot** (the internal connector is SDIO, not storage). Per-minute SQLite writes go straight onto irreplaceable eMMC; Ubuntu Desktop alone recommends 25 GB.
- It is genuinely cheap — Janpara sold 80 units at ¥1,980 with AC in 2022, Mercari ~¥4,200 — and fine as a Pi-hole-only appliance, but 2 GB RAM + eMMC fails the stated Docker + unlimited-writes requirement. Do not buy the 8 GB version at any price for this job.

### 3. Fujitsu FUTRO S740 and other FUTRO models

**FUTRO S740 — RECOMMENDED (best Japan availability)**
- CPU: Celeron J4105 only (4C/4T, 1.5–2.5 GHz), VT-x present.
- RAM: **1× DDR4 SO-DIMM**, official 4–8 GB; **16 GB DDR4-2400 works** (PC Watch used Crucial CT16G4SFD824A; other speeds may not be recognised). 4 GB is enough for the stated workload; 8 GB is the sweet spot.
- Storage: **1× M.2 SATA slot** (stock modules only 8/16/32/64 GB — the common Japan config is 32 GB). PC Watch is explicit that the main slot is SATA; NVMe was added only via a Wi-Fi-slot adapter hack — do not buy an NVMe drive for the main slot. Replace with a 2242/2280 M.2 SATA 128–256 GB SSD for logging headroom and wear life.
- LAN/USB/power: 1× GbE Realtek RTL8111, USB 3.0 ×2 + USB 2.0 ×4, DisplayPort ×2, external **20 V adapter** (stock ~40 W, 5.5/2.5 mm barrel; PC Watch bought compatible 19 V 65 W adapters at ¥1,659 when units came AC-less).
- Idle/noise: Fujitsu datasheet **long idle 5.01 W**; PC Watch lists 4 W; owner reports ~3–5 W. **Fanless**, metal mesh chassis, ~36×165×147 mm, ~0.6 kg.
- Linux: proven — Japanese owners run Ubuntu Server as a Raspberry Pi replacement; BIOS via F2, USB boot via F12, Secure Boot can be toggled (Ubuntu boots either way), and you must disable keyboard-error halt for headless use. UEFI/GPT only, no legacy boot. No widespread BIOS-lock reports, but confirm at purchase.
- Japan price: **pattern** — Mercari ¥8,000 (4 GB/32 GB, AC incl., sold), Mercari listings at ¥3,800–5,000 for 4 GB ChromeOS Flex units and ¥10,600–14,800 for some 8 GB units (asking, high), Yahoo 5-pack ¥29,000 with AC, PC Watch and Sakisan both independently say ~¥5,000 for 4 GB / ~¥8,000 for 8 GB. Target: **≤¥8,000 with AC; if the SSD is 32 GB, total with a replacement SSD ≈¥11,000–12,000.**

**Other FUTRO — mostly avoid / conditional**
- **S540:** Celeron J4005 (2C/2T), M.2 SATA 8–64 GB, fanless, similar chassis. Usable if materially cheaper than an S740, but half the cores for usually similar money in Japan; no verified Japan price pattern found. Conditional.
- **S720 / S920:** older AMD G-series, larger, higher idle, DDR3 era. Cheap in Europe (~€30 for S920) but no comparable Japan bargain pattern found. Avoid for a new purchase.
- **S940 / S5011 / S7011 / S9011:** newer/rarer in Japan, no sub-¥12,000 pattern found. Not hidden gems *yet* — set an alert, do not chase.
- **FUTRO thin-client laptops (MA574 etc.) and MU937:** occasionally ¥2,000–3,500 as Akiba junk, but batteries/screens/keyboards are failure points for a headless server. Avoid.

### 4. HP t630 / t640 / t740

**t640 — RECOMMENDED (rank 1 if the lot price is real for you)**
- CPU: Ryzen Embedded R1505G, 2C/4T, 2.4–3.3 GHz — per-core performance well above J4105; more than enough here.
- RAM: **2× DDR4 SO-DIMM, official 32 GB.** Storage: **1× M.2 socket accepting SATA *or* NVMe** (PCIe 3.0 x4 measured) — the only top candidate where a cheap NVMe 256 GB is a drop-in logging drive. Some configs are 16 GB eMMC modules — check what is fitted.
- LAN/USB/power: 1× GbE Realtek, DisplayPort ×3, USB-C + USB 3, external **45 W, 19.5 V, 4.5 mm HP adapter** (smaller plug than t630 — a missing adapter is harder to substitute from a junk box).
- Idle/noise: HP QuickSpecs **8.45 W long idle** (32 GB/ThinPro config); **4.2 W headless measured on Ubuntu 24.04**, ~21 W load. **Fanless.**
- Linux: standard UEFI, Ubuntu/Debian/Proxmox documented; check BIOS password and that the M.2 drive is present.
- Japan price: the ¥3,980/¥4,980 Akiba Palette Town lot (Nov 2026, multiple units photographed, 4 GB/32 GB) is a **single-shop pattern, not an online pattern** — Mercari/Yahoo supply of t640 in Japan is thin compared with FUTRO/Wyse. If you cannot get that lot, do not overpay online; fall back to S740/5070.

**t630 — CONDITIONAL / recommended as fallback**
- GX-420GI 4C, 2× DDR4 SO-DIMM to 32 GB, **2× M.2 SATA** (2280 + 2242, no NVMe), GbE, 65 W 19.5 V 7.4 mm adapter, fanless. Two drives is genuinely useful (OS / logs separation).
- Weakness: HP long idle **10.9 W** — at/over the 10 W target, and the CPU is older/slower per core than t640/J4105-class machines in bursts. At ¥3,200 (single Mercari-style listing, AC incl.) it is still excellent value; at ¥8,000+ it is not.

**t740 — AVOID for this workload**
- Ryzen Embedded V1756B 4C/8T, 32 GB, PCIe slot — powerful, but ServeTheHome measured **19–20 W idle**, it has a **fan** (loud under load), a 90 W adapter, and Japan prices are well above budget. It solves problems this workload does not have.

### 5. Lenovo ThinkCentre Tiny / NEC / Fujitsu ESPRIMO Q

- **M720q / M920q (i3/i5-8xxxT/9xxxT):** excellent Linux machines (2× SO-DIMM, NVMe + 2.5″ bay options, GbE), but Japan Mercari pattern is **¥23,500–30,000** for working i3 units; a junk i5 M720q at ¥15,000 was a single listing. Fan, idle typically ~8–12 W (not verified per-listing). **Over budget — price comparison only, as the mission anticipated.**
- **M715q Gen 1 (Ryzen 3 2200GE / Ryzen 5 Pro 2400GE):** Mercari **¥16,000 pattern**, loaded units ¥24,800–26,000. Closer, but still over the ¥15,000 stretch once shipping/extras are counted, and it is a 35 W-class fan-cooled APU. Conditional only if found ≤¥12,000 with AC + SSD.
- **M625q / M625q Thin Client:** the trap Tiny — E2-9000e / A4-9120e / A9-9420e dual-cores, thin-client versions with 32 GB storage. Performance is Wyse 3040-class in a prettier case. **Avoid** unless <¥4,000 and you accept the CPU.
- **M710q/M700 Tiny (6th/7th gen):** occasional ~¥10,000–24,800 listings; fan, older, no advantage over a ¥5,000 S740 for this workload.
- **NEC Mate Type MC (超小型, i3-8100/9100T):** the NEC equivalent of ESPRIMO Q — Rakuten used shops ¥19,800–25,800, i.e. over budget; the slim-tower Mate ML/ME/MB models are not mini PCs at all. No hidden-gem pattern found. **ESPRIMO Q556 (6th gen)** at ¥8,000–11,000 on Mercari is the cheaper NEC/Fujitsu-mini route, but fan + age make it conditional at best.
- **ESPRIMO Q558:** see shortlist rank 5. Socketed LGA1151, M.2 NVMe + 2.5″, **internal PSU (just a power cord — no brick to lose, a real advantage)**, but ~1.9 L with a fan and a DVD drive you do not need, and idle for the 35 W T-series CPUs is not documented under 10 W. Buy only the cheap G4900/i3-8100T configs; the i7-8700T listings at ¥45,800 are desktop money.

### 6. Intel NUC 6th/7th gen, BRIX, Shuttle

- **NUC7i3DNK / NUC7i3BNH (i3-7100U):** Mercari pattern **~¥10,500–11,000** (multiple near-identical listings), NUC6i3SYH ~¥13,000–14,500, NUC6CAYH (J3455) barebones ¥7,200–7,700 with **no RAM/SSD**. 2× SO-DIMM, M.2 (DNK is M.2-only), GbE, 19 V adapter. Linux is flawless, but there is a **small fan** (audible with age, a 24/7 failure point), idle is typically ~6–10 W, and a complete NUC7i3 at ¥11,000 leaves no budget headroom vs a ¥5,000–8,000 fanless thin client. Conditional.
- **NUC5CPYH (N3050) at ¥4,199–5,600:** dual-core Braswell, slow, fan — avoid when J4105 quads cost ¥1,000 more.
- **Gigabyte BRIX / Shuttle XH/DH series:** no sub-¥12,000 complete-unit pattern was found in Japan searches for late 2026; Shuttle DH models are good (fanless industrial variants exist) but trade at a premium. **Could not verify as bargains** — do not recommend on price.

### 7. Chromebox conversions (MrChromebox) — conditional, for tinkerers only

- Hardware on paper is superb: ASUS Chromebox 3 (CN65) with i7-8550U, HP Chromebox G2 with i7, upgradeable SO-DIMM + M.2 SATA, GbE, fan (small) in most.
- Japan prices are **scattered single listings, not a pattern:** CN60 (Haswell) ¥4,000–5,000, CN62 i7-5500U ¥5,980, Chromebox 3 i7-8550U ¥13,800, HP G2 i7 ¥14,800 (all Mercari/Rakuma sold listings). Stock is far thinner than in the US because Chromebox was never a big Japan corporate fleet product.
- Real difficulty: **Full-ROM UEFI requires opening the case and removing the write-protect screw/jumper (or battery disconnect), carries a small brick risk, and is impossible on enterprise-enrolled units** (Developer Mode blocked by policy — "walk away" if enrolled). The no-open RW_LEGACY/SeaBIOS path exists (one ASUS Chromebox 3 → Ubuntu Server report claims ~40 min) but leaves non-standard boot behaviour for a headless 24/7 box. Also: stock storage is often a **16 GB M.2 SATA** module, RAM 4 GB, and the WP screw location/board name must match MrChromebox's supported list exactly.
- Verdict: **conditional** — a ¥5,980 CN62 or a sub-¥8,000 Chromebox 3 Celeron/i3 is a fun bargain *if* you verify board name, non-enrolled status and WP method before paying. It is not the reliable first choice the S740/5070/t640 are, and at ¥13,800+ it loses to them outright.

### 8. Japan-specific corporate off-lease oddities

- **Fujitsu FUTRO S740** *is* the Japan oddity that matters — a German/Japanese corporate thin client with low domestic demand outside hobbyists (see §3).
- **Dell OptiPlex 3050/3040 Micro, Celeron G3900T configs:** ¥2,860–4,720 single listings (8 GB / 128–256 GB SSD, AC incl. in some) — the cheapest *complete* x86 boxes found. But G3900T is a 35 W desktop chip with a fan; idle will not match a J4105 thin client, and CPU performance per watt is poor. Conditional spare, not the main pick.
- **HP ProDesk 400 G4 DM / EliteDesk 800 G2/G3 DM (Celeron/Pentium configs):** the HP analogue of the above; retail used prices in Japan are usually ¥15,800+ (Akiba sale for ProDesk 400 G4 DM), so no gem pattern at Celeron level was verified.
- **Signage / STB players (BrightSign, most NEXCOM/I-O DATA/Elecom signage boxes): AVOID.** BrightSign units are proprietary ARM players (a Yahoo XD234 sold at ¥29,800 — signage value, not PC value) and cannot run Debian as a normal PC. Only buy a signage box if its listing proves a standard x86 PC motherboard (some Shuttle/industrial PCs were rebadged for signage) — otherwise it is e-waste for this purpose.
- **I-O DATA / Elecom mini PCs:** no used sub-¥12,000 x86 server-suitable pattern found; their cheap boxes are typically Android/signage or Windows sticks. Could not verify — treat as not recommended.

### 9. Traps to avoid when buying used corporate thin clients in Japan

1. **AC adapter missing (AC欠品 / AC無し):** the single biggest hidden cost. PC Watch paid ¥1,659 per compatible adapter for AC-less S740s. Prices differ by plug: FUTRO 20 V 5.5/2.5 mm (generic-friendly), Wyse 5070 Dell barrel, HP t640 19.5 V **4.5 mm** vs t630 **7.4 mm** (not interchangeable), ThinkCentre 65 W square-tip. Add ¥1,500–3,000 + shipping if not included — a ¥4,000 AC-less unit can cost more than a ¥6,600 complete one.
2. **Storage stripped or tiny:** lots marked ストレージ無し / SSD抜き取り, or stock 8/16/32 GB modules. For per-minute SQLite/CSV writes, plan on a **replaceable ≥128 GB SSD from day one**; never run this workload long-term on soldered eMMC (3040, M625q thin-client, 16 GB Chromebox modules).
3. **Wrong SSD interface:** Wyse 5070 and FUTRO S740 main slots are **M.2 SATA only** (NVMe not detected / not supported); t630 is SATA-only; t640 and ESPRIMO Q/NUC take NVMe. Ordering the wrong type is the most common wasted purchase.
4. **BIOS / supervisor password & management locks:** off-lease units can have a BIOS password (Wyse guide authors flag the "Unlock" padlock), Fujitsu supervisor passwords, Lenovo Computrace, or ChromeOS enterprise enrolment (fatal for Chromebox). Require "BIOSパスワード無し / BIOS入れる" in the listing or ask before bidding.
5. **RAM form/speed pickiness:** S740 = 1 slot, DDR4-2400 for 16 GB; Wyse 5070 has documented module sensitivity. A "4 GB" unit + a ¥3,000–8,000 upgrade stick can erase the bargain — price the 8 GB unit first.
6. **"Windows 11 対応 / Office付き" retail markup:** Rakuten/Yahoo Shopping refurbishers sell Wyse 5070s at ¥22,500–45,980 and Q558 i7s at ¥45,800. For Linux the Windows licence, WPS Office and "初期設定済み" are worth ¥0. Buy from ヤフオク/メルカリ/じゃんぱら/秋葉原ジャンク系 (湘南通商, アキバパレットタウン, PCコンフル etc.) instead.
7. **Fan vs fanless:** t740, all Tiny/Q/NUC/OptiPlex Micro models have small fans — noise + a wear part at 24/7. The top 3 picks are fanless for a reason.
8. **Headless gotchas:** enable "no keyboard error halt", "restore on AC power loss / 前回状態に復帰", and Wake-on-LAN before deploying; S740 owners specifically flag the keyboard setting.
9. **Junk wording:** ジャンク / 通電OKのみ / 動作未確認 means no return and possibly no RAM/SSD/AC. Sakisan's advice for S740s — buy as if one unit may be bad — only works at ¥5,000, not at ¥12,000.
10. **Shipping + multiples:** Yahoo lots of 3–5 units (S740 5-pack ¥29,000) are the cheapest per unit *if* you want a spare/cold standby — for a 24/7 service, a ¥5,800 spare S740 is arguably better insurance than a warranty.

### 10. Raspberry Pi 4/5 cost-competitiveness in Japan, late 2026 — brief

**Not competitive, and the gap widened sharply in 2026.** Raspberry Pi raised prices repeatedly (Dec 2025–Oct 2026) citing memory costs. Switch Science prices checked 2026-12-02: **Pi 5 4 GB ¥22,990 / 8 GB ¥36,300; Pi 4 4 GB ¥20,900 / 2 GB ¥14,630 — board only.** Add the required 27 W USB-C PD PSU (~¥2,000), case + active cooler (~¥2,000–3,000), and — for this write-heavy workload, microSD is not acceptable — an NVMe HAT + SSD (~¥5,000–8,000): a responsible Pi 5 4 GB build is **≈¥32,000–36,000**, roughly **3× the total cost** of an S740/5070/t640 that is faster in x86 software, has a real replaceable SSD, a metal case and PSU included, and no ARM image hunting. Even a used Pi 4 must beat ¥5,000 complete to compete, which the new-price anchor makes unlikely. PC Watch made the same point in 2022 ("ラズパイが高いなら5千円の中古シンクラを使えばいいじゃない") when a Pi was "¥20,000+"; in late 2026 it is truer.

## Could not verify

- Live, in-stock confirmation at Iosys / Sofmap / Janpara / Hard Off online for a specific S740/5070/t640 unit on 2026-12-07 — prices above are search-index listings, shop SNS posts (t640, Nov 2026) and dated Akiba sale reports; stock rotates by lot and must be re-checked at purchase.
- FUTRO S540, BRIX and Shuttle complete-unit Japan price patterns under ¥12,000 — searches returned specs or premium listings only.
- Per-model idle power for ESPRIMO Q558 and OptiPlex 3050 Micro in the exact cheap configs — no trustworthy measured figure found; both are treated as likely >10 W due to 35 W-class desktop CPUs + fans.
- Whether the Akiba Palette Town t640 lot includes AC adapters — the SNS posts show price tags/specs (4 GB/32 GB) but the adapter inclusion could not be confirmed from the posts.

## Sources

All read 2026-12-07 via web index; PC Watch, Sakisan and MiniLabHQ also opened and read in full.

- PC Watch, FUTRO S740 ×3 home HCI (¥5,000 pattern, AC ¥1,659, DDR4-2400 16 GB, M.2 SATA main slot, 4 W): https://pc.watch.impress.co.jp/docs/column/kaimono/1464643.html
- Sakisan's cafe, FUTRO S740 owner notes (¥5,000–10,000 plentiful, 8 GB ~¥8,000, Ubuntu, BIOS/headless settings): https://www.sakisan.com/
- Mercari, FUTRO S740 4 GB/32 GB AC付き ¥8,000 (sold): https://jp.mercari.com/shops/product/WWosW6tPHsMMvbTj6mauoj
- Yahoo Auctions, FUTRO S740 5台セット ¥29,000 AC付き: https://auctions.yahoo.co.jp/jp/auction/j1205478531
- Fujitsu FUTRO S740 datasheet (J4105, long idle 5.01 W): https://objects.icecat.biz/objects/mmo_57194653_1581574509_2446_30363.pdf
- Parkytowers, FUTRO S740 hardware (1 SO-DIMM, M.2 SATA flash, 20 V, idle 5 W): https://www.parkytowers.me.uk/thin/Futro/s740/
- ComputingForGeeks, thin-client homelab comparison (Wyse 5070 2.7 W measured / M.2 SATA only, t640 4.2 W / NVMe, S740 3–5 W): https://computingforgeeks.com/best-used-thin-client-homelab/
- Yahoo Auctions, Wyse 5070 J4105 ¥6,600: https://auctions.yahoo.co.jp/jp/auction/w1223106705
- Yahoo Auctions, Wyse 5070 J5005 8 GB/64 GB AC欠品 ¥4,000: https://auctions.yahoo.co.jp/jp/auction/b1191702353
- AKIBA PC Hotline!, Wyse 5070 at Janpara ¥9,980 with AC (2024-11-02): https://akiba-pc.watch.impress.co.jp/docs/news/news/1636503.html
- Hermitage (GDM), Wyse 5070 junk ¥5,500 storage-removed (2026-07-31): https://www.gdm.or.jp/crew/2026/0801/646523
- Instagram / Akiba Palette Town, HP t640 ¥3,980 & ¥4,980 tax-in, R1505G/4 GB/32 GB (2026-11-24): https://www.instagram.com/p/DgIDQzEv7Y_/
- MiniLabHQ, HP t620/t630/t640 homelab guide (t640 NVMe + 2×SO-DIMM 32 GB + fanless + 45 W 4.5 mm; t630 2× M.2 SATA + 65 W 7.4 mm): https://minilabhq.com/posts/hp-t620-t630-t640-thin-client-homelab/
- ServeTheHome, HP t740 review (V1756B, idle 19–20 W, fan, 90 W): https://www.servethehome.com/hp-t740-thin-client-review-tinyminimicro-with-pcie-slot-amd-ryzen/3/
- AKIBA PC Hotline!, Wyse 3040 at Janpara ¥1,980 ×80 units (Atom x5-Z8350/2 GB/8 GB eMMC): https://akiba-pc.watch.impress.co.jp/docs/wakiba/find/1456023.html
- iTechGuides, Wyse 3040 review (soldered 2 GB / 8–16 GB eMMC, no upgrades): http://itechguides.com/dell-wyse-3040-review-is-this-tiny-thin-client-still-worth-buying/
- Mercari search, Lenovo ThinkCentre (M715q ¥16,000 pattern; M720q i3 ¥23,500–27,500): https://jp.mercari.com/s/380608
- Mercari/Doorzo search, ESPRIMO Q558 (low configs ¥5,690–10,360; i7 ¥45,800): https://www.doorzo.com/ja/search?keywords=esprimo%20q558&website=mercari
- Mercari search, Intel NUC (NUC7i3 ~¥10,500–11,000 pattern; NUC6CAYH bare ¥7,200–7,700): https://jp.mercari.com/s/326606
- Rakuma/Fril search, Chromebox (CN60 ¥4,000–5,000; CN62 i7 ¥5,980; Chromebox 3 i7 ¥13,800): https://fril.jp/s?query=asus%20chromebox%203%20cn65%20teemo
- RunBareMetal, MrChromebox UEFI guide (open case, WP screw/jumper, 1–2 h, moderate, brick risk): https://runbaremetal.com/guides/mrchromebox-uefi-linux-chromebook/
- ALIKS.AI, ASUS Chromebox 3 → Ubuntu Server (RW_LEGACY ~40 min, enterprise-enrolled = walk away): https://aliks.ai/en/blog/chromebox-ubuntu-server
- ASCII.jp, ThinkCentre M625q Tiny / Thin Client launch (E2-9000e thin-client, A9-9420e standard): https://ASCII.jp/elem/000/001/676/1676763/
- ISSOH / Switch Science price check 2026-12-02 (Pi 5 4 GB ¥22,990, 8 GB ¥36,300; Pi 4 4 GB ¥20,900, 2 GB ¥14,630): https://www.issoh.co.jp/tech/details/8373/
