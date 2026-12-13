# Combined router + light server machine in Japan (researched 2026-12-11 JST)

## Summary

**Bottom line: combining wins only in two situations.** (a) You were going to buy a
ThinkCentre Tiny / resident mini-PC anyway — then adding a riser + Intel NIC for
roughly ¥5,000–9,000 turns it into a far better SQM router than the WHW03, and the
tiny server workload rides along for free. (b) You find the under-the-radar NEC
rebadge / i3 Tiny build below ~¥20,000 total, or a used Beelink EQ12 below ~¥20,000.
If neither applies, **keep separate**: the WHW03 is already owned (¥0 incremental)
and a server-only thin client at <¥8,000 beats any combined build on cost and on
failure isolation. A combined box bought at ¥30,000+ purely to replace a working
WHW03 + an ¥8,000 thin client does not pay back — it buys SQM headroom and lower
latency under load, not savings.

Confidence: prices are mostly `index` (search-result) evidence, labelled pattern vs
single listing below; the EQ14 Japan specification was `verified live`. SQM figures
for N100 are measured by third parties; for i3-8100T / i5-8500T they are estimates
(no direct CAKE benchmark found) and labelled as such.

### Ranked shortlist (total build cost, Japan, shipped-ish)

| # | Build | Total | LAN | Idle | Verdict |
|---|-------|-------|-----|------|---------|
| 1 | NEC Mate MKL31C-4 (i3-8100T, = M720q-class Tiny) or M720q i3 + 01AJ940 riser + used I350-T4 | ~¥13,000–20,000 | onboard GbE + 4× I350 GbE | ~10–14W class (est. from M720q) | **Recommended value pick**, conditional on riser fit/BIOS check |
| 2 | ThinkCentre M920q/M720q i5-8500T 16GB + riser + used I350-T4 (or single i226-V card) | ~¥24,000–30,000 | i219 + 4× I350 | 12–15W measured (STH, quad-core unit) | **Recommended** if buying Tiny anyway; best core isolation (6C) |
| 3 | Used Beelink EQ12 N100 16GB (dual I225-V 2.5GbE) | ¥16,100–23,000 (single listings) | 2× I225-V | 12.1–14.3W measured (CNX) | **Conditional**: check I225 revision, fan, seller |
| 4 | New Beelink EQ14 N150 16GB/500GB, Japan version | ¥26,240 (Jan 2025 Amazon JP) to ~¥31,800 coupon price seen later | **2× Realtek GbE** (Japan SKU) | ~9W class (unverified for JP SKU) | **Conditional, OpenWrt only** — not OPNsense, gigabit cap |
| 5 | HP EliteDesk 800 G4 DM i5-8500T + Flex IO / M.2 E-key i210 | base ¥12,300–15,800 (single listings) + module (JP price unverified) | i219-LM + 1 | ~8–11W class | Conditional; module sourcing is the problem |
| — | CWWK/Topton N100 4× i226-V fanless | JP Amazon barebone ¥54,804–56,959 (Sep 2026) + RAM/SSD; AliExpress much cheaper, unverified JPY total | 4× i226-V | <10W (STH via secondary) | Avoid at JP price; import only if total ≤¥35k landed |

Against the separate-buy baseline (Tiny <¥30,000 + thin client <¥8,000 = <¥38,000,
or WHW03 ¥0 + thin client <¥8,000): builds 1–3 beat the first baseline; none beats
the second on cost alone.

## Findings

### 1. Lenovo ThinkCentre M720q / M920q / M920x + riser + I350-T4

- **Platform.** M720q (B360, I219-V, no vPro) and M920q (Q370, vPro/AMT, I219-LM)
  share the Tiny5 chassis: 2× DDR4 SO-DIMM (32GB official, 64GB reported working on
  M920q), 1× M.2 NVMe + Wi-Fi slot, 2.5" bay **shared with the PCIe riser — fitting
  a NIC deletes the 2.5" bay**. M920x adds a second NVMe slot and 65W CPU options
  but needs the 135W adapter and is scarce/premium in Japan; not worth it here.
  Sources: https://computingforgeeks.com/best-used-tiny-pc-homelab/ (index),
  https://minipcs.allbutnew.com/model/lenovo-thinkcentre-m920x (index).
- **Riser.** 01AJ940 = PCIe x16 physical / x8 electrical for Tiny5
  (M720q/M920q/M920x/P330); 01AJ929 is the x4 variant — either is plenty for a
  gigabit/2.5GbE NIC. M90q Gen1+ uses different risers (5C50W00876/77), do not mix.
  The riser is **not** included in typical Japanese used listings (they are office
  configs); budget it separately, plus the rear bracket/baffle for the NIC.
  Clone 01AJ940 on Amazon JP was ¥1,646 (checked 2026-12-06,
  https://web-price.info/app/amazon_db_system/product_history.php?asin=B0CBP9VJC9&days=180 , index);
  a Japan-based M920q owner reports risers at ¥2,000–3,000 online
  (https://luislogs.com/posts/upgrading-our-home-internet-to-10-gbps/ , index);
  AliExpress risers are ~US$6.50–16.75 before shipping (index, import caveat).
  The specific I350-T4 rear bracket for M720q/M920q/P330 (also listed as fitting
  NEC Mate MC-3/4/5/6) was on Yahoo Auctions at ¥2,280 start / ¥2,480 buy-now,
  ending 2026-12-12 (single listing, https://aucview.aucfan.com/yahoo/q1253883490/ , index).
- **NIC.** Used genuine I350-T4 (Fujitsu/Lenovo/Intel pulls) on Yahoo Auctions:
  a 7-day sample showed multiple sales with ¥5,500 as the repeated top price and
  averages around ¥3,000–4,750 (pattern, Apr 2026 sample,
  https://www2.noncky.net/analyze?query=Intel Server , index). Contrast Rakuten
  retail: 10Gtek I350-T4-compatible new ¥14,798 and genuine Intel ¥33,000+
  (https://search.rakuten.co.jp/search/mall/i350+intel/100026/ , index) — **buy the
  NIC used on Yahoo/Mercari, not retail**. Alternatives: used I350-T2 ¥6,000–6,600
  on Rakuten (index, same URL); new single-port i226-V PCIe cards ¥3,680–6,056 on
  Amazon JP/Rakuten (index, https://search.kakaku.com/%E3%83%8D%E3%83%83%E3%83%88%E3%83%AF%E3%83%BC%E3%82%AF%E6%A9%9F%E5%99%A8%20%E3%83%8D%E3%83%83%E3%83%AF%E3%83%BC%E3%82%AF%E3%82%AB%E3%83%BC%E3%83%89%20%E3%83%91%E3%82%BD%E3%82%B3%E3%83%B3/ )
  — one i226-V port + onboard i219 is enough for WAN/LAN and gives 2.5GbE future-proofing,
  but a quad I350 gives spare ports for AP/management separation and clean
  passthrough (see Architecture). Check the card includes the low-profile bracket.
- **Base unit prices, Japan.** M920q i5-8500T/8GB/256GB won on Yahoo at ¥20,000 +
  ¥760 shipping = ¥20,760; the same author puts shop-refurbished M720q at
  ¥27,000–32,000 and Yahoo/flea-market M920q at ~¥20,000 (pattern, 2026,
  https://www.funailog.com/blog/2026/home-assistant-m920q-proxmox/ , index).
  Aucfan samples: M920q i5-8500T/16GB/256GB ¥18,000; M720q i5-8400T/8GB/256GB
  ¥11,550–18,001 depending on condition/OS (pattern,
  https://aucfan.com/intro/q-M920q/ and https://aucfan.com/intro/q-thinkcentre.20i5/ , index).
  Mercari single listings: M720q i5-8500T/16GB ¥18,350 + shipping; M720q 16GB/256GB
  ¥19,800 shipped (single listings, index). This matches the user's "<¥30,000"
  observation — but note 16GB/512GB shop units with warranty sit at ¥27,880–29,800
  (index), so the saving is in accepting Yahoo/Mercari risk.
- **Power/noise/adapter.** ServeTheHome measured M920q idle 12–15W at 120V
  (quad-core unit), quiet at idle, audible under sustained load; a 65W adapter
  throttled it, 90W recommended, and Lenovo specifies 135W for the factory
  I350-T4 option (https://www.servethehome.com/lenovo-thinkcentre-m920-and-m920q-tiny-guide-and-review/3/ , index).
  In practice an I350-T4 adds only a few watts; a genuine 90W slim-tip is the
  sensible minimum, 135W if cheap. Reject listings with no adapter or a
  non-genuine one (Lenovo/Dell bricks carry ID signalling; wrong bricks can lock
  clocks). One M720q+I350-T4 OPNsense build measured ~9.85W idle at DC input
  (single owner, https://github.com/kotonohasw/m720qtiny.opnsense , index) — treat
  10–15W as the realistic band depending on C-states/NIC.
- **Pitfalls.** BIOS supervisor/MEBx passwords on off-lease units — test F1 entry
  immediately / ask seller (https://minipcs.allbutnew.com/model/lenovo-thinkcentre-m920q , index).
  Computrace, missing 2.5" caddy (irrelevant if riser fitted), Wi-Fi card often absent.
- **Verdict: recommended** (build 2), and the i3 variant is the value play (build 1).

### 2. N100/N150 dual-2.5GbE: EQ12, EQ14, Topton/CWWK

- **Beelink EQ12 (N100, 4C/4T, 1× DDR5 SO-DIMM, M.2 2280 + 2.5" bay, 2× Intel
  I225-V 2.5GbE, 12V/3A adapter, two small fans).** Japan used single listings:
  ¥16,100 (16GB/500GB) and ¥23,000 sold-out (16GB/500GB, originally ¥39,800 in
  Feb 2024) (index, https://item.fril.jp/ee72d4ff518b8c1e3c77b512c3e59eb7 ).
  CNX measured idle 12.1W (Windows, 1 LAN) to 14.3W (Ubuntu, 2 LAN), max noise
  34.3 dBA next to the unit (https://www.cnx-software.com/2023/05/16/beelink-eq12-review-intel-processor-n100-mini-pc-windows-11-truenas-pfsense-ubuntu/ , index).
  So the "6W TDP" chip does **not** make a 6W system; it idles like the Tiny.
  **I225-V revision trap:** B1/B2 steppings had a hardware erratum (disconnects/
  packet loss), B3 (SLNMH/SLMNG, REV_03) is the fixed one
  (https://community.intel.com/t/intel-network-i225-v-nework-issue-persist-even-after-fw-upgrade/92334?page=6 , index).
  EQ12 production post-dates B3, but verify in Device Manager/`lspci` if possible
  and stress-test both ports; also disable EEE/ASPM if links drop. At gigabit
  link speed the erratum is largely moot, which suits a 600Mbps line.
- **Beelink EQ14 (N150) — the Japan trap.** The Japan/Amazon JP unit reviewed by
  PC Watch (2025-01-07) has **dual Realtek Gigabit Ethernet**, 16GB DDR4, 500GB,
  internal PSU, ¥26,240 (verified live 2026-12-11,
  https://pc.watch.impress.co.jp/docs/column/nishikawa/1652152.html ).
  Beelink also sells a dual-2.5GbE I226-V variant abroad; the product name alone
  does not tell you which you are getting (index,
  https://homelabrouter.com/beelink-eq14/ ). For OpenWrt/Linux the Realtek GbE
  version is fine at 600Mbps and is a clean new-with-warranty option; for
  OPNsense/FreeBSD it is the wrong box. A later coupon price of ¥31,800 (1TB)
  was reported by PC Watch (index) — current JP price unverified.
- **Topton/CWWK 4× i226-V fanless.** Technically ideal (silent, <10W idle per
  ServeTheHome via secondary sources, 4 Intel ports), but **Japan pricing kills
  it**: Amazon JP barebones were ¥54,804 (CWWK N150) and ¥56,959 in Sep 2026,
  before RAM/SSD (index, https://ai-hub-lab.com/gadget/gadget-firewall-minipc/ ).
  AliExpress configured prices quoted abroad range US$129–356 depending on
  source/date — too inconsistent to convert to a trustworthy JPY total; treat as
  import-only, verify the listing really says Intel i226-V (cheaper Realtek
  variants exist), expect no meaningful warranty, possible import tax, and
  check BIOS restore-on-AC-loss and thermal paste quality. Only buy if landed
  total with 16GB+SSD is ≤~¥35,000.
- **Verdict:** EQ12 used = conditional recommended; EQ14 JP = conditional
  (OpenWrt-only); CWWK/Topton = avoid at JP prices.

### 3. HP t740 / Wyse 5070 Extended / EliteDesk Mini / OptiPlex Micro / ESPRIMO Q

- **HP t740** (Ryzen V1756B 4C/8T, 2× SO-DIMM, half-height PCIe x16/x8, onboard
  Realtek RTL8111H, 90W adapter, fan): ServeTheHome measured **19–20W idle**,
  65–90W load, loud at the top end, keep add-in cards ≤10W
  (https://www.servethehome.com/hp-t740-thin-client-review-tinyminimicro-with-pcie-slot-amd-ryzen/3/ , index).
  Japan: used ¥33,550 on Rakuten, new-old-stock ¥39,800–44,800 (index) — before
  buying a NIC. **Avoid**: double the idle power (~¥2,700/yr extra per 10W at
  an assumed ¥31/kWh) and over budget.
- **Dell Wyse 5070 Extended** (J5005/J4105 4C, PCIe slot in Extended chassis):
  the Extended is the only router-suitable one and is scarce in Japan; standard
  5070s are cheap (¥3,580–9,980 in 2024–25 reports, index,
  https://akiba-pc.watch.impress.co.jp/docs/news/news/1636503.html ) but have no
  slot. J4105 single-core is weak for CAKE at 600Mbps both ways (estimate:
  borderline). **Avoid as combined box; fine as server-only.**
- **HP EliteDesk 800 G4/G5 Mini** (i5-8500T/9500T 6C, 2× SO-DIMM to 64GB,
  2× M.2, I219-LM): Japan single listings ¥12,300–15,800 for 16GB/256–512GB
  (index) — cheaper than Tiny because no riser cult. Second LAN via Flex IO:
  G4/G5 module 3TQ26AA / L042111-001/002; note at least one variant is a
  Realtek RTL8153 (USB Ethernet in disguise) and owners report non-detection
  on Intel minis (index, https://h30434.www3.hp.com/t5/Desktop-Hardware-and-Upgrade-Questions/Flex-IO-1gb-NIC-is-not-being-detected-on-intel-minis/td-p/9194010 ).
  The good 2.5GbE Flex IO V2 (M74416-001, I225) fits G6+, not G4/G5
  (https://www.servethehome.com/hp-elitedesk-mini-2-5gbe-flex-io-v2-nic-intel-i225-m74416-001/ , index);
  800 G6 Mini Japan listings were ¥18,200–39,900 (single listings, index), so a
  G6 + Flex IO 2.5G could work but module JP availability/price is unverified.
  Alternative second LAN: M.2 A+E-key Intel I210 adapter in the Wi-Fi slot
  (exists, e.g. Jetway/industrial parts, index https://jetwayipc.com/products/page/11/?orderby=date )
  — cable/bracket routing in a 1L chassis is DIY and pricing is import-grade.
  **Conditional** only if you can source the module first.
- **Dell OptiPlex 7060/7070 Micro:** no PCIe, no internal second NIC (USB only);
  7080 has a configuration-dependent second-Ethernet option that must be
  verified from a rear photo (index, https://tinylabfinder.online/compare/7070-micro-vs-7080-micro ).
  **Avoid** for this mission (router-on-a-stick/USB traps below).
- **Fujitsu ESPRIMO Q558/Q958:** single GbE, no expansion path, and Japan shop
  prices are high (¥26,800–39,800 for i3/i5 units, index,
  https://www.dospara.co.jp/SBR1391/IC686020.html ). **Avoid.**

### 4. Japan-specific off-lease oddities

- **NEC Mate type MC (MKL31C-4 / PC-MKL31CZG4)** is the standout: a Lenovo-Tiny-class
  ultra-small chassis (the I350 bracket listing explicitly covers NEC Mate
  MC-3/4/5/6) with i3-8100T (4C/4T, 3.1GHz), typically 8GB/256GB, and Japan
  listings repeatedly at **¥5,040–11,200** (multiple single listings, index;
  e.g. ¥8,980 with 90-day warranty, AC adapter **not** included, on Rakuma).
  Demand is low because it says NEC/i3, not ThinkCentre/i5. Risks: confirm the
  PCIe riser connector is present and 01AJ940-compatible before buying the NIC,
  confirm adapter inclusion (budget a genuine Lenovo/NEC slim-tip if missing),
  BIOS password check. With riser (¥1,646–3,000) + used I350-T4 (¥3,500–5,500) +
  bracket (¥2,280–2,480 if needed): **~¥13,000–20,000 total**.
- ThinkStation P330 Tiny / M910x share the riser ecosystem and occasionally
  undercut M920q; same search keywords apply. SFF desktops (EliteDesk 800 G4 SFF
  etc.) have real PCIe slots and appear ~¥9,800 (single listing, index) but are
  larger, hungrier at idle, and fan-noisier — only if size/power don't matter.
- **Janpara:** its own online shop has been suspended since an unauthorised-access
  incident on 2026-11-24; physical stores and EC-mall shops (Rakuten/Yahoo/au PAY)
  are operating (index, https://business.form-mailer.jp/fms/6c436d6f382392 ).
  Don't rely on janpara.co.jp stock checks right now.

### 5. SQM capability at ~600Mbps and gigabit

User's shaped load is ~560 down + ~472 up ≈ 1.03Gbps aggregate (evening profile
much less). Download shaping costs more (ingress via IFB) than upload.

- **N100/N150: measured, plenty.** One tester ran CAKE at 1,350–1,400Mbps on an
  EQ12-class N100 at ≤40% on a single core, line-limited
  (https://wiki.stoplagging.com/books/technical-guides/page/x86-routers-for-gigabit-sqm-with-openwrt/export/pdf , index).
  OpenWrt forum owner of a passive 4-port N100: 1Gbps CAKE yes, 2.5Gbps no
  (https://forum.openwrt.org/t/can-intel-n100-mini-pc-reach-gigabit-sqm-or-even-2-5g-sqm/242772 , index).
  So 600/472 both-ways in a VM is comfortable; full gigabit both-ways is
  plausible but not proven by these sources.
- **i5-8500T (6C): estimate, plenty at 600, likely gigabit.** No direct CAKE
  benchmark found; single-core performance is in the same class as N100 with
  more cores for isolation. Labelled estimate.
- **i3-8100T (4C, 3.1GHz): estimate, fine at 600/472, gigabit CAKE borderline**
  especially virtualised; fq_codel+simple.qos (the user's current setup) is
  cheaper than CAKE and the safe choice on this CPU. If gigabit SQM headroom is
  a must, buy the i5 or N100/N150.
- fq_codel uses ~15% less CPU than CAKE (index, https://www.stoplagging.com/ ).
  Keep hardware/software flow offloading **off** on shaped interfaces.

### 6. Architecture

**Recommended: Proxmox VE + OpenWrt VM + Debian LXC.**
- Pass the whole I350-T4 (or i226 card) through to OpenWrt via VFIO — each I350
  function is its own IOMMU group on this class of hardware (verify with
  `find /sys/kernel/iommu_groups` before committing); keep onboard I219 on the
  host as Proxmox management + LXC bridge. This gives bare-metal NIC behaviour,
  keeps management alive if OpenWrt dies, and avoids virtio bridge overhead on
  the gaming path. Virtio-bridge also works at 600Mbps and is simpler, but adds
  host CPU work per packet and couples latency to host scheduling; if used,
  never use emulated e1000.
- Core isolation: 6-core Tiny — pin OpenWrt VM to 2 cores (`taskset`/affinity via
  VM config), give Debian LXC a CPU limit (`cpulimit` 1–2 cores) and lower
  priority; the per-minute API/logistic job is noise at this scale. 4-core
  (i3/N100) — 2 cores router, server capped at 1, host shares the rest.
  Disable server cron bursts during gaming only if you ever observe jitter;
  measure first.
- **Bare-metal OpenWrt + Docker:** lowest latency/complexity, but Docker on
  OpenWrt fights nftables/firewall4, sysupgrades are painful with extra
  packages, and the router becomes the server (security + reboot coupling).
  Acceptable only if the "server" stays truly tiny and you rebuild images
  deliberately. Not recommended as the main design.
- **OPNsense (VM or bare):** cannot run the Linux/Docker workload, so it still
  needs Proxmox beside it; its shaper is fq_codel-based, not CAKE; it demands
  Intel NICs (FreeBSD `igb`/`igc` drivers; Realtek needs the os-realtek-re
  plugin and remains the weak point — index,
  https://opnsenselab.com/posts/best-nic-for-opnsense-home-firewall/ ).
  Choose only if you prefer its UI/firewall over CAKE; for this user OpenWrt
  preserves existing SQM profiles/config knowledge.
- **Tailscale:** run it in the Debian LXC as subnet router (needs `/dev/net/tun`
  passed into the unprivileged LXC + IP forwarding; index,
  https://www.xda-developers.com/syncthing-and-tailscale-gave-me-a-private-cloud/ ).
  Behind CGNAT it will use DERP relays when hole-punching fails — same as today,
  unaffected by which box hosts it. Keeping Tailscale out of the OpenWrt VM
  means router config stays clean; it still dies with the host.
- **Single point of failure:** host reboot/kernel update = whole LAN offline
  for minutes; a dead SSD/adapter = offline until repaired. Mitigations: keep
  the WHW03 configured as a cold spare (swap two cables to restore service),
  Proxmox backups of the OpenWrt VM + LXC to USB/NAS, genuine spare AC adapter,
  schedule updates outside gaming hours. If that downtime is unacceptable,
  keep router and server separate — this is the strongest argument against
  combining, stronger than cost.

### 7. Search keywords (Yahoo Auctions / Mercari / Rakuma)

- Base: `M720q i5-8500T` / `M920q 16GB` / `ThinkCentre Tiny i5` /
  `NEC Mate MKL31C-4` / `MKL31C` / `Mate MC-4 ミニPC` / `P330 Tiny`
- Riser/bracket: `01AJ940` / `01AJ929` / `ThinkCentre Tiny ライザー` /
  `M720q I350 ブラケット` / `Tiny PCIe ライザーカード`
- NIC: `I350-T4 ロープロファイル` / `I350T4V2` / `Intel 4ポート LANカード` /
  `I350-T2` / `i226-V LANカード`
- EQ12/EQ14: `Beelink EQ12 N100 16GB` / `EQ14 N150` (then verify LAN chipset
  in the listing photos/description — Realtek GbE vs I226-V)
- HP: `EliteDesk 800 G4 DM` / `800 G6 DM` / `Flex IO LAN 3TQ26AA` / `M74416-001`
- Always check in listing: `ACアダプタ付属` (genuine, wattage), `BIOSパスワードなし`,
  SSD/RAM actually included, `ジャンク` / `動作未確認` = parts-only pricing.

### 8. Traps

- **USB Ethernet for WAN/LAN:** re-enumeration, CPU cost, latency jitter,
  interface renaming. The HP Flex IO 1GbE module can literally be USB inside.
  Never for the gaming path.
- **Router-on-a-stick (single NIC + VLANs):** halves effective bandwidth on a
  gigabit port (your 560+472 already exceeds it), needs a managed switch, and
  couples WAN/LAN failure. Only with 2.5GbE + managed switch, and still second-best.
- **Realtek under OPNsense/FreeBSD:** plugin-dependent, watchdog timeouts;
  fine under Linux/OpenWrt. This decides EQ14-JP and t740 onboard usability.
- **I225-V B1/B2 erratum:** check revision; gigabit link speed mitigates.
- **Missing parts in used listings:** riser, NIC bracket, AC adapter, 2.5"
  caddy, Wi-Fi card. Price the *complete* build before bidding.
- **BIOS/MEBx passwords, Computrace** on off-lease units; test on arrival
  inside the return window.
- **Fan noise:** Tiny/EQ12/EQ14 are quiet at idle, audible under sustained CPU;
  t740 and SFF boxes are bedroom-hostile. Fanless CWWK is silent but hot —
  don't bury it in a closed cabinet.
- **AliExpress imports:** chipset substitution (Realtek for Intel), tax,
  weeks of shipping, effectively no warranty. Labelled import-only above.

### 9. Bottom line for this user

1. If a Tiny/resident PC purchase is happening anyway: **M920q/M720q i5-8500T
   (≤¥21,000 Yahoo/Mercari) + 01AJ940 clone riser + used I350-T4 + bracket,
   total ~¥24,000–30,000**, Proxmox + OpenWrt VM (NIC passthrough, 2 pinned
   cores) + Debian LXC (CPU-capped, Tailscale subnet router), WHW03 demoted to
   AP and kept as cold spare. This is the best latency/stability outcome.
2. If minimising spend is the point: **NEC MKL31C-4 build at ≤¥20,000 total**
   (verify riser fit first) or a **used EQ12 at ≤¥20,000** (verify I225
   revision). Either beats separate-buying on cost *and* upgrades SQM.
3. If neither price appears: **keep separate** — WHW03 routing + <¥8,000 thin
   client server. Do not pay JP retail for CWWK/Topton (¥55k+ barebone),
   t740 (¥33.5k+, 20W idle), or ESPRIMO Q (single LAN, ¥27k+).
4. New-with-warranty fallback: EQ14 Japan version (~¥26,000–32,000) running
   OpenWrt only, accepting Realtek gigabit LANs.

## Could not verify

- Current (Dec 2026) Amazon JP price of EQ14 and whether any JP listing is the
  I226-V variant; PC Watch price is Jan 2025.
- Japan price/availability of HP Flex IO modules (3TQ26AA, M74416-001) and
  M.2 E-key I210 adapters.
- Landed JPY total for AliExpress CWWK/Topton configured units (sources conflict).
- Direct CAKE benchmarks for i3-8100T / i5-8500T; SQM verdicts there are estimates.
- Whether every NEC MKL31C-4 unit has the riser connector populated — must be
  checked per listing/photo.
- Live stock at Iosys/Sofmap/Hard Off/PC Koubou (index evidence only); Janpara
  online shop suspended, stores/EC malls operating per its notice.

## Sources

- https://pc.watch.impress.co.jp/docs/column/nishikawa/1652152.html (verified live 2026-12-11; EQ14 JP spec/price, article 2025-01-07)
- https://www.funailog.com/blog/2026/home-assistant-m920q-proxmox/ (index; M920q Yahoo ¥20,760, shop ¥27–32k)
- https://aucfan.com/intro/q-M920q/ ; https://aucfan.com/intro/q-thinkcentre.20i5/ (index; auction price patterns)
- https://aucview.aucfan.com/yahoo/q1253883490/ (index; I350 bracket ¥2,280/2,480, NEC MC compat)
- https://www2.noncky.net/analyze?query=Intel Server (index; I350-T4 Yahoo sales pattern)
- https://web-price.info/app/amazon_db_system/product_history.php?asin=B0CBP9VJC9&days=180 (index; 01AJ940 clone ¥1,646)
- https://search.rakuten.co.jp/search/mall/i350+intel/100026/ (index; retail NIC prices)
- https://www.servethehome.com/lenovo-thinkcentre-m920-and-m920q-tiny-guide-and-review/3/ (index; M920q idle/adapter)
- https://www.servethehome.com/hp-t740-thin-client-review-tinyminimicro-with-pcie-slot-amd-ryzen/3/ (index; t740 19–20W idle)
- https://www.cnx-software.com/2023/05/16/beelink-eq12-review-intel-processor-n100-mini-pc-windows-11-truenas-pfsense-ubuntu/ (index; EQ12 idle/noise)
- https://ai-hub-lab.com/gadget/gadget-firewall-minipc/ (index; CWWK JP Amazon ¥54,804 barebone, Sep 2026)
- https://wiki.stoplagging.com/books/technical-guides/page/x86-routers-for-gigabit-sqm-with-openwrt/export/pdf (index; N100 CAKE 1,350–1,400Mbps measured)
- https://forum.openwrt.org/t/can-intel-n100-mini-pc-reach-gigabit-sqm-or-even-2-5g-sqm/242772 (index; N100 CAKE 1G yes / 2.5G no)
- https://community.intel.com/t/intel-network-i225-v-nework-issue-persist-even-after-fw-upgrade/92334?page=6 (index; I225-V steppings)
- https://opnsenselab.com/posts/best-nic-for-opnsense-home-firewall/ (index; Intel vs Realtek on FreeBSD)
- https://homelabrouter.com/beelink-eq14/ (index; EQ14 Realtek vs I226-V variants)
- https://business.form-mailer.jp/fms/6c436d6f382392 (index; Janpara shop suspension)
- https://www.dospara.co.jp/SBR1391/IC686020.html (index; ESPRIMO Q558 ¥39,800)
- https://akiba-pc.watch.impress.co.jp/docs/news/news/1636503.html (index; Wyse 5070 ¥9,980, 2024)
- https://github.com/kotonohasw/m720qtiny.opnsense (index; M720q+I350 build, ~9.85W idle)
- https://luislogs.com/posts/upgrading-our-home-internet-to-10-gbps/ (index; riser ¥2,000–3,000 in Japan)
- https://computingforgeeks.com/best-used-tiny-pc-homelab/ ; https://minipcs.allbutnew.com/model/lenovo-thinkcentre-m920x ; https://tinylabfinder.online/compare/7070-micro-vs-7080-micro (index; platform specs)
- https://www.xda-developers.com/syncthing-and-tailscale-gave-me-a-private-cloud/ (index; Tailscale LXC subnet router)
