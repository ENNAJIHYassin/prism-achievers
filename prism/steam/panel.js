// SPDX-License-Identifier: GPL-3.0-or-later
// Added to Steam's windows by steam_panel.py. Draws an "Achievements" section like Steam's own on
// the library page of a game that has a set with us, and a full list when it's clicked.
// It only adds elements to the page; it never changes Steam's own ones, and it takes them out again
// when the app closes (or stops pinging, if it was killed). Its look is copied, while
// it runs, from a neighbouring Steam section (title font and colour, box background, corners,
// spacing), so it keeps matching Steam when Steam restyles.
(function () {
  if (window.__atPanel) return;

  const TIER = {silver: '#c4ced9', gold: '#f0c446', diamond: '#8cdcff', master: '#4cd98f'};
  const HEADERS = ['FRIENDS WHO PLAY', 'ACHIEVEMENTS', 'SCREENSHOTS', 'TRADING CARDS', 'NOTES',
                   'CONTROLLER', 'YOUR STUFF', 'INFO', 'WORKSHOP'];
  // PlayStation-style rarity levels, as in tiers.py.
  const RARITY = [[5, 'Ultra Rare'], [10, 'Very Rare'], [20, 'Rare'], [50, 'Uncommon'], [101, 'Common']];
  const ICON = 52, GAP = 6;
  const S = {data: {}, appid: null, hero: null, el: null, modal: null, tip: null, sig: '', ping: Date.now(), timer: null,
             modalUpdate: null, fresh: new Set()};
  // The app pings every few seconds. Without a ping for this long (the app was closed or crashed),
  // the panel takes itself out of Steam's page.
  const ORPHAN_MS = 20000;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
      (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const rarityName = (p) => (p == null ? null : (RARITY.find(([below]) => p < below) || [0, null])[1]);
  const whenFull = (iso) => new Date(iso).toLocaleString(undefined, {year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
  const when = (iso) => new Date(iso).toLocaleDateString(undefined, {year: 'numeric', month: 'short', day: 'numeric'});
  // An unlock's date over its time, like the website: "15th Dec 2026" / "4:29:28 AM".
  const ordinal = (n) => { const s = ['th', 'st', 'nd', 'rd'], v = n % 100; return n + (s[(v - 20) % 10] || s[v] || s[0]); };
  const stamp = (a) => {
    const d = new Date(a.unlocked_at);
    const date = `${ordinal(d.getDate())} ${d.toLocaleDateString('en-US', {month: 'short'})} ${d.getFullYear()}`;
    const time = d.toLocaleTimeString(undefined, {hour: 'numeric', minute: '2-digit', second: '2-digit'});
    return `<div class="at-stamp${a.casual ? ' casual' : ''}" title="Unlocked ${esc(whenFull(a.unlocked_at))}"><b>${esc(date)}</b>`
      + `<small>${esc(time)}</small>${a.casual ? '<span class="at-casual">Casual</span>' : ''}</div>`;
  };

  const css = `
  .at-section{margin:0 0 16px;font-family:"Motiva Sans",Arial,Helvetica,sans-serif}
  .at-section.at-floating{position:fixed;right:24px;top:150px;width:320px;z-index:50}
  .at-section.at-behind{visibility:hidden}
  .at-h{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#8f98a0;margin:0 0 8px;
    display:flex;justify-content:space-between;align-items:baseline}
  .at-via{font-size:10px;letter-spacing:.04em;opacity:.9;text-transform:none;display:inline-flex;align-items:center}
  .at-box{background:rgba(35,38,46,.92);border-radius:3px;padding:12px 14px 14px;color:#dcdedf;font-size:13px}
  .at-latest{display:flex;gap:10px;align-items:center;margin-bottom:10px;cursor:pointer}
  .at-latest .at-ico{width:64px;height:64px}
  .at-latest small{display:block;color:#8b929a;font-size:11px}
  .at-latest b{color:#fff;font-weight:500}
  .at-sub{color:#acb2b8;margin-bottom:6px}.at-sub b{color:#fff;font-weight:500}
  .at-bar{height:6px;background:#3d4450;border-radius:3px;overflow:hidden;margin-bottom:12px}
  .at-bar>div{height:100%;background:linear-gradient(90deg,#1a9fff,#4ec5ff);border-radius:3px}
  .at-sets{display:flex;gap:3px;height:6px;margin-bottom:4px}
  .at-seg{background:#3d4450;border-radius:3px;overflow:hidden}
  .at-seg>div{height:100%}
  .at-seg.base>div{background:linear-gradient(90deg,#1a9fff,#4ec5ff)}
  .at-seg.dlc>div{background:#a78bfa}.at-seg.challenge>div{background:#f0566b}
  .at-xset{display:grid;grid-template-columns:minmax(90px,170px) 1fr auto;align-items:center;gap:8px;font-size:11px;color:#8b929a;margin:-6px 0 12px}
  .at-xset .n{color:#dcdedf;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .at-xset .n em{font-style:normal;font-size:9px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;margin-left:5px}
  .at-xset .bar{height:5px;border-radius:3px;background:#3d4450;overflow:hidden}.at-xset .bar>div{height:100%;border-radius:3px}
  .at-xset .c b{color:#dcdedf;font-weight:600}
  .at-xset.dlc .bar>div{background:#a78bfa}.at-xset.dlc .n em{color:#a78bfa}
  .at-xset.challenge .bar>div{background:#f0566b}.at-xset.challenge .n em{color:#f0566b}
  .at-seg.played>div{background:#8b929a}.at-seg.beaten>div{background:linear-gradient(90deg,#1a9fff,#4ec5ff)}.at-seg.mastered>div{background:linear-gradient(90deg,#1f9e5c,#4cd98f)}
  .at-stepkey{display:flex;gap:3px;font-size:11px;color:#8b929a;margin-bottom:12px}
  .at-stepkey span{white-space:nowrap;min-width:0;overflow:hidden;text-overflow:ellipsis}
  .at-status.casual.beaten,.at-status.casual.mastered{background:transparent;box-shadow:inset 0 0 0 1.5px currentColor}
  .at-status.beaten.casual{color:#6cc2ff}.at-status.mastered.casual{color:#4cd98f}
  .at-casual{font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#acb2b8;border:1px solid #5c6370;border-radius:3px;padding:0 4px;margin-right:4px}
  .at-stepkey b{color:#dcdedf;font-weight:600}.at-stepkey b.tick{color:#4cd98f}.at-stepkey .played::before{display:none}
  .at-stepkey span::before{content:'';display:inline-block;width:7px;height:7px;border-radius:50%;background:#8b929a;margin-right:5px}
  .at-stepkey .beaten::before{background:#1a9fff}.at-stepkey .mastered::before{background:#4cd98f}
  .at-key{display:flex;gap:10px;flex-wrap:wrap;font-size:11px;color:#8b929a;margin-bottom:12px}
  .at-key i{display:inline-block;width:7px;height:7px;border-radius:2px;margin-right:4px}
  .at-key .base i{background:#1a9fff}.at-key .dlc i{background:#a78bfa}.at-key .challenge i{background:#f0566b}
  .at-status{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;
    padding:2px 8px;border-radius:3px;margin-left:6px;vertical-align:1px}
  .at-status.played{background:#3d4450;color:#acb2b8}
  .at-status.beaten{background:#1a4a7a;color:#9fd3ff}
  .at-status.mastered{background:linear-gradient(90deg,#1f9e5c,#7fe0aa);color:#03210f}
  .at-type{font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:#9fd3ff;margin-top:4px}
  .at-label{font-size:11px;color:#8b929a;text-transform:uppercase;letter-spacing:.05em;margin:10px 0 6px}
  .at-icons{display:flex;flex-wrap:nowrap;gap:${GAP}px;overflow:hidden}
  .at-ico{width:${ICON}px;height:${ICON}px;border-radius:50%;background:transparent;object-fit:cover;display:block;flex:none;cursor:pointer}
  .at-ico.locked{filter:grayscale(1) brightness(.45)}
  .at-more{width:${ICON}px;height:${ICON}px;flex:none;border-radius:4px;background:#2a2f38;color:#acb2b8;
    display:flex;align-items:center;justify-content:center;font-size:12px;cursor:pointer}
  .at-btn{margin-top:14px;width:100%;padding:8px 0;border:0;border-radius:3px;cursor:pointer;
    background:#3d4450;color:#dcdedf;font:inherit;font-size:12px;letter-spacing:.04em}
  .at-btn:hover{background:#4a5361;color:#fff}
  .at-tip{position:fixed;z-index:2147483647;max-width:280px;background:#0e1116;border:1px solid #2f3742;
    border-radius:4px;padding:9px 11px;color:#dcdedf;font:12px "Motiva Sans",Arial,sans-serif;
    box-shadow:0 6px 18px rgba(0,0,0,.55);pointer-events:none}
  .at-tip .t{color:#fff;font-size:13px;margin:2px 0 3px}.at-tip .d{color:#9aa1a9}
  .at-tip .w{color:#8b929a;margin-top:6px;font-size:11px}
  .at-tier{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.06em}
  .at-mark{display:inline-block;width:11px;height:10px;margin-right:5px;vertical-align:-1px;
    background:linear-gradient(100deg,#ff6b8b,#ffb84d,#5ee0a0,#4fb3ff,#a77bff);clip-path:polygon(50% 0,100% 100%,0 100%)}
  .at-modal{position:fixed;inset:0;background:rgba(0,0,0,.72);z-index:2147483600;display:flex;
    align-items:center;justify-content:center;font-family:"Motiva Sans",Arial,Helvetica,sans-serif}
  .at-sheet{position:relative;width:min(1200px,94vw);height:92vh;overflow:auto;background:#181c22;border-radius:4px;
    box-shadow:0 10px 40px rgba(0,0,0,.6);color:#dcdedf}
  .at-sheet-head{position:relative;padding:40px 28px 22px;overflow:hidden}
  .at-art-bg{position:absolute;inset:-40px;background-size:cover;background-position:center;filter:blur(28px) brightness(.38) saturate(1.2);transform:scale(1.1)}
  .at-sheet-head::after{content:'';position:absolute;inset:0;background:linear-gradient(180deg,rgba(24,28,34,0) 40%,#181c22)}
  .at-top{position:relative;z-index:1;display:flex;gap:18px;align-items:flex-start}
  .at-cap{width:146px;height:219px;object-fit:cover;border-radius:2px;box-shadow:0 6px 20px rgba(0,0,0,.55);flex:none;background:#2a2f38}
  .at-cap.none{display:flex;align-items:center;justify-content:center}
  .at-cap.none i{width:56px;height:50px;background:linear-gradient(100deg,#ff6b8b,#ffb84d,#5ee0a0,#4fb3ff,#a77bff);clip-path:polygon(50% 0,100% 100%,0 100%)}
  .at-titles{flex:1;min-width:0;padding-top:30px}
  .at-brand{display:inline-flex;align-items:center;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
    color:#fff;background:rgba(0,0,0,.35);border:1px solid rgba(255,255,255,.14);border-radius:3px;padding:3px 8px;margin-bottom:10px}
  .at-brand .at-mark{width:12px;height:11px;margin-right:6px}
  .at-titles h2{margin:0 0 4px;font-size:26px;color:#fff;font-weight:700;line-height:1.15}
  .at-meta{font-size:13px;color:#b8bcbf;margin-bottom:14px}.at-meta .sep{color:#5c6370;margin:0 8px}
  .at-meta .at-status{margin-left:0}
  .at-card{background:rgba(32,37,45,.85);border-radius:3px;padding:14px 16px 12px}
  .at-card-t{font-size:15px;color:#fff;margin-bottom:10px}.at-card-t span{color:#8b929a}
  .at-card .at-bar{height:8px;margin-bottom:2px}
  .at-close{position:fixed;top:calc(4vh - 17px);right:calc((100vw - min(1200px,94vw)) / 2 - 17px);z-index:2147483601;width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,.25);
    background:rgba(0,0,0,.45);color:#dcdedf;font-size:20px;line-height:30px;cursor:pointer;padding:0}
  .at-close:hover{color:#fff;background:rgba(0,0,0,.7)}
  .at-tools{position:sticky;top:0;z-index:3;display:flex;justify-content:flex-end;align-items:center;gap:14px;
    padding:12px 28px;background:#181c22;border-bottom:1px solid #232831}
  .at-filter{background:transparent;color:#dcdedf;border:0;font:inherit;font-size:13px;cursor:pointer}
  .at-filter option{background:#1b1f26}
  .at-search{width:200px;background:#2a2f38;border:1px solid #333a45;border-radius:3px;color:#fff;font:inherit;font-size:13px;padding:8px 10px}
  .at-search:focus{outline:none;border-color:#4fb3ff}
  .at-groups{padding:6px 28px 24px}
  .at-gh{position:sticky;top:57px;z-index:2;background:#181c22;padding:10px 0;box-shadow:0 1px 0 #232831;display:flex;align-items:center;gap:8px;margin:12px 0 0;font-size:13px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#b8bcbf}
  .at-gh::before{content:'';width:4px;height:14px;border-radius:2px;background:#1a9fff}
  .at-gh.dlc::before{background:#a78bfa}.at-gh.challenge::before{background:#f0566b}.at-gh.other::before{background:#8b929a}
  .at-gh em{font-style:normal;font-size:10px;padding:1px 6px;border-radius:3px;letter-spacing:.06em}
  .at-gh.dlc em{background:#3a2f5c;color:#cbb8ff}.at-gh.challenge em{background:#4a2026;color:#ff9aa6}
  .at-gh .c{color:#8b929a;font-weight:400;letter-spacing:0}
  .at-part{display:flex;align-items:baseline;gap:8px;margin:14px 0 4px;padding:2px 0 2px 10px;border-left:3px solid #1a9fff;font-size:13px;font-weight:600;color:#dfe3e6}
  .at-part.master{border-left-color:#4cd98f}
  .at-part .c{color:#8b929a;font-weight:400}.at-part small{color:#8b929a;font-weight:400;font-size:11px}
  .at-gbar{flex:1;max-width:160px;height:4px;border-radius:2px;background:#3d4450;overflow:hidden;margin-left:6px}
  .at-gbar>div{height:100%;background:#1a9fff}.at-gh.dlc .at-gbar>div{background:#a78bfa}.at-gh.challenge .at-gbar>div{background:#f0566b}
  .at-credit{padding:0 28px 22px;font-size:11px;color:#6f7782}
  .at-empty{color:#8b929a;padding:30px 0;text-align:center}
  .at-row{display:flex;gap:14px;align-items:center;padding:10px 8px;border-bottom:1px solid #232831}
  .at-row:hover{background:rgba(255,255,255,.03)}
  .at-row .at-ico{width:60px;height:60px;cursor:default}
  .at-row .at-name{color:#fff;font-size:14px;font-weight:600;margin:2px 0}
  .at-row .at-desc{color:#9aa1a9;font-size:12px}
  .at-tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}
  .at-tg{font-size:10px;line-height:15px;padding:0 6px;border-radius:3px;background:#2a3140;color:#b8c0cc}
  .at-tg.missable,.at-tg.choice{background:#4a2026;color:#ff9aa6}
  .at-tg.difficulty,.at-tg.skill,.at-tg.no_hit,.at-tg.speedrun,.at-tg.restriction{background:#3a2a55;color:#cdb4ff}
  .at-tg.secret,.at-tg.collectible,.at-tg.luck{background:#1f3d2d;color:#8fe3b5}
  .at-tg.grind,.at-tg.playthrough,.at-tg.build{background:#45351a;color:#f3cd7d}
  .at-row .at-side{margin-left:auto;text-align:right;font-size:12px;color:#8b929a;white-space:nowrap;padding-left:12px}
  .at-row.locked .at-name{color:#9aa1a9}
  /* Unlocked, like the website: a faint cyan row, a cyan ring on the badge, the date over the time in cyan. */
  .at-row:not(.locked){background:rgba(18,166,201,.10)}
  .at-row:not(.locked):hover{background:rgba(18,166,201,.16)}
  .at-row:not(.locked) .at-ico{box-shadow:0 0 0 2px var(--ring,#12a6c9)}
  .at-row.t-master:not(.locked) .at-ico{box-shadow:0 0 0 2px var(--ring),0 0 12px 3px rgba(138,92,255,.5)}
  .at-stamp{display:flex;flex-direction:column;align-items:flex-end;line-height:1.3;margin-bottom:3px}
  .at-stamp b{color:#5fd3ef;font-size:12.5px;font-weight:600}
  .at-stamp small{color:#3fb2cf;font-size:11px}
  .at-stamp.casual b,.at-stamp.casual small{color:#8b929a}
  .at-stamp .at-casual{margin-top:3px}
  .at-row.at-fresh{animation:at-fresh 3s ease-out}
  @keyframes at-fresh{0%,40%{background:rgba(102,192,244,.22)}100%{background:transparent}}

  /* ---- Big Picture (and Steam Deck Game Mode): measured from Steam's own Achievements section and list there. */
  .at-bp{margin:0 0 16px;color:#fff;font-family:"Motiva Sans",Arial,Helvetica,sans-serif;font-size:16px}
  .at-bp-h{display:flex;align-items:baseline;gap:10px;margin:0 0 10px;font-size:18px;line-height:22px;font-weight:500}
  .at-bp-h .at-via{font-size:12px;font-weight:400;color:#b8bcbf}
  .at-bp-box{background:rgba(103,112,123,.2);margin-bottom:8px}
  .at-bp-strip{display:flex;align-items:center;gap:20px;padding:10px;background:#23262e;color:#ccc}
  .at-bp-strip .n{white-space:nowrap}.at-bp-strip .n i{font-style:normal;color:#888}
  .at-bp-strip .at-status{font-size:11px;margin-left:10px}
  .at-bp-bar{flex:1;height:10px;margin:6px 0;border-radius:8px;background:#060a0e;overflow:hidden;display:flex}
  .at-bp-bar>div{height:100%;background:#1a9fff}
  .at-bp-body{padding:10px}
  .at-bp-row{display:flex;align-items:flex-start;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;margin:0 -10px;padding:0 10px}
  .at-bp-row::-webkit-scrollbar{display:none}
  .at-bp-ico{flex:none;display:flex;gap:16px;padding:8px 0;margin-right:8px;cursor:pointer;outline:none;border-radius:2px}
  .at-bp-ico .at-ico{width:74px;height:74px;cursor:pointer;box-shadow:0 0 3px rgba(0,0,0,.33)}
  .at-bp-ico.got .at-ico{box-shadow:0 0 0 2px var(--ring,#12a6c9),0 0 3px rgba(0,0,0,.33)}
  .at-bp-ico.small .at-ico{width:52px;height:52px}
  .at-bp-ico .txt{display:none;flex-direction:column;width:230px;overflow:hidden}
  .at-bp-ico:hover,.at-bp-ico:focus{background:#3d4450;padding:8px}
  .at-bp-ico:hover .txt,.at-bp-ico:focus .txt{display:flex}
  .at-bp-ico .txt b{font-size:16px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .at-bp-ico .txt span{font-size:13px;font-weight:300;line-height:16px;color:rgba(255,255,255,.5);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .at-bp-ico .txt small{font-size:12px;color:#b8bcbf;margin-top:auto}
  .at-bp-label{margin:12px 0 0;font-size:12px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;color:#b8bcbf}
  .at-bp-foot{display:flex;justify-content:flex-end;padding:0 10px 10px}
  .at-bp-btn{border:0;border-radius:2px;padding:8px 16px;background:#3d4450;color:#fff;font:inherit;font-size:14px;cursor:pointer}
  .at-bp-btn:hover,.at-bp-btn:focus,.at-bp-btn.at-gp{background:#67707b;outline:none}
  .at-bp-ico.at-gp{background:#3d4450;padding:8px;box-shadow:inset 0 0 0 2px rgba(255,255,255,.85)}
  .at-bp-ico.at-gp .txt{display:flex}
  .at-bp-btn.at-gp{box-shadow:0 0 0 2px rgba(255,255,255,.85)}
  .at-bpl-r.at-gp,.at-bpl-back.at-gp,.at-bpl-tools .at-gp{background:rgba(61,68,80,.95);box-shadow:inset 0 0 0 2px rgba(255,255,255,.8)}

  .at-bpl{position:fixed;inset:0;z-index:2147483600;overflow:auto;background:#0e141b;color:#dcdedf;font-family:"Motiva Sans",Arial,Helvetica,sans-serif}
  .at-bpl-bg{position:fixed;inset:-60px;background-size:cover;background-position:center top;filter:blur(40px) brightness(.42) saturate(1.3);transform:scale(1.1);pointer-events:none}
  .at-bpl-bg::after{content:'';position:absolute;inset:0;background:linear-gradient(180deg,rgba(14,20,27,.15) 0,rgba(14,20,27,.85) 70%,#0e141b)}
  .at-bpl-in{position:relative;padding:20px 15px 40px}
  .at-bpl-back{display:inline-flex;align-items:center;gap:6px;border:0;background:rgba(0,0,0,.35);color:#dcdedf;font:inherit;font-size:14px;padding:7px 14px;border-radius:2px;cursor:pointer;margin-bottom:16px}
  .at-bpl-back:hover,.at-bpl-back:focus{background:#3d4450;color:#fff;outline:none}
  .at-bpl-head{display:flex;gap:16px;align-items:flex-start;margin-bottom:16px}
  .at-bpl-head .at-cap{width:146px;height:219px}
  .at-bpl-t{flex:1;min-width:0;padding-top:24px}
  .at-bpl-t h1{margin:4px 0 6px;font-size:26px;font-weight:700;color:#fff;line-height:1.15}
  .at-bpl-meta{font-size:15px;color:#dcdedf;margin-bottom:14px}.at-bpl-meta .sep{color:#67707b;margin:0 10px}
  .at-bpl-meta .at-status{margin-left:0}
  .at-bpl-prog{background:rgba(35,38,46,.65);padding:14px 16px}
  .at-bpl-prog .t{font-size:16px;color:#fff;margin-bottom:8px}.at-bpl-prog .t i{font-style:normal;color:#9a9fa5}
  .at-bpl-prog .at-bp-bar{margin:0 0 4px}
  .at-bpl-prog .at-sets{height:10px;margin:0 0 4px}.at-bpl-prog .at-seg{border-radius:8px;background:#060a0e}
  .at-bpl-prog .at-stepkey,.at-bpl-prog .at-xset{font-size:12px}
  .at-bpl-prog .at-xset{margin:2px 0 6px}
  .at-bpl-tools{position:sticky;top:0;z-index:3;display:flex;justify-content:flex-end;align-items:center;gap:16px;padding:10px 8px;margin:0 -8px;background:rgba(14,20,27,.92)}
  .at-bpl-tools select{background:transparent;border:0;color:#fff;font:inherit;font-size:16px;cursor:pointer}
  .at-bpl-tools select option{background:#1b1f26}
  .at-bpl-tools input{width:240px;background:#0b0f14;border:1px solid #2a2f38;color:#fff;font:inherit;font-size:15px;padding:9px 12px;border-radius:2px}
  .at-bpl-tools input:focus{outline:none;border-color:#1a9fff}
  .at-bpl-set{display:flex;align-items:center;gap:10px;margin:22px 8px 2px;font-size:17px;font-weight:700;color:#fff}
  .at-bpl-set em{font-style:normal;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;padding:2px 7px;border-radius:2px}
  .at-bpl-set.dlc em{background:#3a2f5c;color:#cbb8ff}.at-bpl-set.challenge em{background:#4a2026;color:#ff9aa6}
  .at-bpl-set .c{font-size:14px;font-weight:400;color:#9a9fa5}
  .at-bpl-gh{padding:16px 8px 6px;font-size:13px;line-height:17px;font-weight:700;color:#9a9fa5;text-transform:uppercase}
  .at-bpl-r{display:flex;align-items:center;gap:8px;padding:12px 12px 12px 8px;border-bottom:1px solid rgba(255,255,255,.08);outline:none}
  .at-bpl-r:hover,.at-bpl-r:focus{background:rgba(61,68,80,.75)}
  .at-bpl-r .at-ico{width:54px;height:54px;cursor:default;margin-right:4px;box-shadow:0 0 3px rgba(0,0,0,.33)}
  .at-bpl-r.got .at-ico{box-shadow:0 0 0 2px var(--ring,#12a6c9),0 0 3px rgba(0,0,0,.33)}
  .at-bpl-r.t-master.got .at-ico{box-shadow:0 0 0 2px var(--ring),0 0 12px 3px rgba(138,92,255,.5)}
  .at-bpl-m{flex:1;min-width:0;display:flex;flex-direction:column;gap:4px}
  .at-bpl-m h3{margin:0;font-size:15px;line-height:20px;font-weight:700;color:#f1f2f3;display:flex;align-items:center;gap:8px}
  .at-bpl-m h3 .at-tier{font-size:10px}
  .at-bpl-m p{margin:0;font-size:13px;line-height:17px;color:#d6d9dc}
  .at-bpl-m .at-tags{margin-top:2px}
  .at-bpl-r.locked h3{color:#c4c8cc}.at-bpl-r.locked p{color:#9a9fa5}
  .at-bpl-when{font-size:13px;line-height:17px;color:#9a9fa5;text-align:right;white-space:nowrap}
  .at-bpl-when .at-casual{margin:0 0 0 6px}
  .at-bpl-rare{min-width:76px;text-align:right;color:#acb2b8}
  .at-bpl-rare b{display:block;font-size:24px;font-weight:700;line-height:28px}
  .at-bpl-rare small{font-size:11px;color:#8b929a}
  .at-bpl-r.at-fresh{animation:at-fresh 3s ease-out}
  .at-bpl .at-empty{padding:40px 0}
  .at-bpl-credit{margin:20px 8px 0;font-size:12px;color:#6f7782}

  /* ---- Steam's own unlock popup, for one of ours (steam_notify.py): our tier colour, rarity glow, Master animation. */
  .pa-card{position:relative;isolation:isolate;box-shadow:inset 3px 0 0 var(--pa-c),0 0 calc(18px * var(--pa-s,0)) calc(2px * var(--pa-s,0)) rgba(167,123,255,calc(.55 * var(--pa-s,0)))}
  .pa-card::before{content:'';position:absolute;inset:0;z-index:2;pointer-events:none;border-radius:inherit;padding:calc(1px + 3px * var(--pa-s,0));
    background:linear-gradient(90deg,#ff6b8b,#ffb84d,#5ee0a0,#4fb3ff,#a77bff,#ff6b8b);background-size:300% 100%;
    -webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask-composite:exclude;
    opacity:0;animation:pa-flow calc(6s - 3s * var(--pa-s,0)) linear infinite}
  .pa-card.pa-glow::before{opacity:calc(.45 + .55 * var(--pa-s,0))}
  @keyframes pa-flow{to{background-position:300% 0}}
  .pa-meta{position:relative;z-index:3;display:flex;flex-wrap:wrap;gap:3px 8px;align-items:center;margin-top:5px;font:700 10px/1.2 "Motiva Sans",Arial,sans-serif;letter-spacing:.06em;pointer-events:none}
  .pa-meta.pa-abs{position:absolute;right:10px;bottom:6px;margin:0}
  .pa-clamp{display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden}
  .pa-meta .t{color:var(--pa-c)}
  .pa-meta .r{background:linear-gradient(90deg,#ff9ab0,#ffd07a,#8ff0c0,#8fd0ff,#c7a8ff);-webkit-background-clip:text;background-clip:text;color:transparent;background-size:200% 100%;animation:pa-flow 4s linear infinite}
  .pa-meta .r.plain{background:none;color:#b8c0cc}
  .pa-card img{box-shadow:0 0 0 2px var(--pa-c)}
  .pa-card svg{color:var(--pa-c)}
  .pa-card.pa-master{background:linear-gradient(180deg,#155238,#082016) !important;
    box-shadow:inset 0 0 0 2px #cdffe2,0 0 22px 4px rgba(60,214,130,.55);
    animation:pa-pulse 1.9s ease-in-out infinite,pa-unfold .5s cubic-bezier(.2,.7,.3,1) .35s both,pa-fold .5s ease-in 4.2s forwards}
  /* Like our own Master popup: it arrives as just the badge, unfolds with the boom of master_open, and folds back
     up with master_close (steam_notify.MASTER_CLOSE_AT) before Steam takes it away. The -40px keep the glow. */
  @keyframes pa-unfold{from{clip-path:inset(-40px calc(100% - var(--pa-tile,80px)) -40px -40px round 4px)}to{clip-path:inset(-40px -40px -40px -40px round 4px)}}
  @keyframes pa-fold{from{clip-path:inset(-40px -40px -40px -40px round 4px)}to{clip-path:inset(-40px calc(100% - var(--pa-tile,80px)) -40px -40px round 4px)}}
  @keyframes pa-pulse{50%{box-shadow:inset 0 0 0 2px #cdffe2,0 0 30px 8px rgba(60,214,130,.8)}}
  .pa-card.pa-master::after{content:'';position:absolute;inset:0;z-index:1;pointer-events:none;border-radius:inherit;
    background:linear-gradient(105deg,transparent 35%,rgba(225,255,238,.35) 50%,transparent 65%);background-size:250% 100%;animation:pa-sweep 2.4s linear infinite}
  @keyframes pa-sweep{from{background-position:150% 0}to{background-position:-100% 0}}
  .pa-card.pa-master .pa-meta .t{color:#cdffe2}
  .pa-spark{position:absolute;z-index:3;width:9px;height:9px;pointer-events:none;opacity:0;animation:pa-twinkle 1.6s ease-in-out infinite}
  .pa-spark::before,.pa-spark::after{content:'';position:absolute;left:4px;top:0;width:1px;height:9px;background:#e1ffee}
  .pa-spark::after{left:0;top:4px;width:9px;height:1px}
  @keyframes pa-twinkle{40%{opacity:1;transform:scale(1.25)}80%{opacity:0;transform:scale(.6)}}
  @media (prefers-reduced-motion:reduce){.pa-card,.pa-card::before,.pa-card::after,.pa-meta .r,.pa-spark{animation:none}}
  `;

  function ensureStyle() {
    // An older copy may have left its styles (and its timer may put them back): ours replace them.
    const old = document.getElementById('at-style');
    if (old && old.dataset.v === '__AT_VERSION__') return;
    if (old) old.remove();
    const st = document.createElement('style');
    st.id = 'at-style';
    st.dataset.v = '__AT_VERSION__';
    st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
  }

  // The game page shows a big hero image whose address contains the app id.
  function currentAppId() {
    const ids = Object.keys(S.data);
    if (!ids.length) return null;
    let best = null, area = 0;
    for (const im of document.images) {
      const src = im.currentSrc || im.src || '';
      for (const id of ids) {
        if (src.indexOf('/' + id + '/') === -1) continue;
        const r = im.getBoundingClientRect();
        if (r.width > innerWidth * 0.45 && r.width * r.height > area) { area = r.width * r.height; best = id; S.hero = src; }
      }
    }
    return best;
  }

  // A Steam section heading in the right-hand column (not ours).
  function steamHeading() {
    const W = innerWidth;
    for (const e of document.querySelectorAll('div,span,h1,h2,h3,h4')) {
      if (e.children.length > 1 || (S.el && S.el.contains(e))) continue;
      const t = (e.textContent || '').trim().toUpperCase();
      if (!t || t.length > 30 || !HEADERS.some((h) => t === h || t.startsWith(h + ' '))) continue;
      const r = e.getBoundingClientRect();
      if (!r.width || r.left < W * 0.55) continue;
      return e;
    }
    return null;
  }

  function columnOf(heading) {
    const W = innerWidth;
    let col = heading;
    while (col.parentElement && col.parentElement !== document.body) {
      if (col.parentElement.getBoundingClientRect().width > W * 0.5) break;
      col = col.parentElement;
    }
    return col;
  }

  // The box under a heading: the first following element with a visible background.
  function boxUnder(heading) {
    const top = heading.getBoundingClientRect().bottom;
    let node = heading;
    for (let up = 0; up < 4 && node; up++, node = node.parentElement) {
      for (let sib = node.nextElementSibling; sib; sib = sib.nextElementSibling) {
        for (const el of [sib, ...sib.querySelectorAll('div')].slice(0, 6)) {
          const cs = getComputedStyle(el);
          const bg = cs.backgroundColor;
          if ((bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') || cs.backgroundImage !== 'none') {
            if (el.getBoundingClientRect().top >= top - 2) return el;
          }
        }
        break;
      }
    }
    return null;
  }

  // Copy Steam's section look onto ours.
  function adopt(heading) {
    const h = S.el.querySelector('.at-h'), box = S.el.querySelector('.at-box');
    const hs = getComputedStyle(heading);
    for (const k of ['color', 'fontSize', 'fontWeight', 'letterSpacing', 'textTransform', 'fontFamily']) h.style[k] = hs[k];
    const b = boxUnder(heading);
    if (b) {
      const bs = getComputedStyle(b);
      box.style.background = bs.backgroundImage !== 'none' ? bs.backgroundImage + ',' + bs.backgroundColor : bs.backgroundColor;
      box.style.borderRadius = bs.borderRadius;
      const gap = b.getBoundingClientRect().top - heading.getBoundingClientRect().bottom;
      if (gap >= 0 && gap < 40) h.style.marginBottom = gap + 'px';
    }
    S.el.dataset.adopted = '1';
  }

  function stats(g) {
    const got = g.items.filter((a) => a.unlocked_at);
    const pts = got.reduce((s, a) => s + (a.points || 0), 0);
    const total = g.items.reduce((s, a) => s + (a.points || 0), 0);
    return {got, pts, total, pct: g.items.length ? Math.round(100 * got.length / g.items.length) : 0};
  }

  function icon(a, cls) {
    const c = 'at-ico' + (!a.unlocked_at ? ' locked' : '') + (cls ? ' ' + cls : '');
    return a.icon ? `<img class="${c}" src="${a.icon}" data-id="${esc(a.id)}" alt="">`
                  : `<div class="${c}" data-id="${esc(a.id)}"></div>`;
  }

  // As many icons as fit in one row (5 to 10: tuned for 16:9 screens, so ultrawide ones don't get
  // a long strip), the last slot becoming "+N" when there are more.
  function iconRow(list, width) {
    const fit = Math.min(10, Math.max(5, Math.floor((width + GAP) / (ICON + GAP))));
    if (list.length <= fit) return list.map((a) => icon(a)).join('');
    return list.slice(0, fit - 1).map((a) => icon(a)).join('') + `<div class="at-more">+${list.length - fit + 1}</div>`;
  }

  // Played / Beaten / Mastered (progress.py), shown once the game has been played.
  const STATUS = {played: 'Played', beaten: 'Beaten', mastered: 'Mastered'};
  function statusChip(g) {
    const p = g.progress;
    if (!p || !g.items.some((a) => a.unlocked_at)) return '';
    // A Beaten or Mastered reached with Casual unlocks: a hollow badge.
    if (p.casual_status) return `<span class="at-status ${p.casual_status} casual" title="Casual">${STATUS[p.casual_status]}</span>`;
    return `<span class="at-status ${p.status}">${STATUS[p.status]}</span>`;
  }
  const BEAT_TIP = 'Beaten: every achievement tagged Main story (the story and an ending; when there are several endings, one is enough).';
  const MASTER_TIP = 'Mastered: these, and the ones to beat the game: every achievement in the set.';
  // One bar in three steps (same as the website): a short Played step, the story to Beaten, the rest to Mastered.
  const kindLabel = (x) => { const k = x.kind === 'dlc' ? 'DLC' : 'Challenges';
    return (x.name || '').toLowerCase().includes(k.toLowerCase().replace(/s$/, '')) ? '' : `<em>${k}</em>`; };
  function setsBar(g) {
    const p = g.progress;
    if (!p || !p.steps) return '';
    const {played, beat, master} = p.steps;
    const pct = (x) => (x.total ? Math.round(100 * x.got / x.total) : 100);
    const steps = [{cls: 'played', flex: '0 0 66px', fill: played ? 100 : 0, label: played ? `<b class="tick">✓</b> Played` : 'Not played'}];
    // "1/6 to beat · 1/45 to master": the second number leaves out the ones to beat, like the headings in the list.
    const mastered = master.got >= master.total && (!beat || beat.got >= beat.total);
    if (beat) steps.push({cls: 'beaten', flex: 40, fill: pct(beat), tip: BEAT_TIP,
                          label: `<b>${beat.got}/${beat.total}</b> ${beat.got >= beat.total ? 'beaten' : 'to beat'}`});
    steps.push({cls: 'mastered', flex: beat ? 50 : 90, fill: pct(master), tip: MASTER_TIP,
                label: `<b>${master.got}/${master.total}</b> ${mastered ? 'mastered' : 'to master'}`});
    const extra = (p.groups || []).filter((x) => x.kind !== 'base');
    return `<div class="at-sets">${steps.map((x) => `<div class="at-seg ${x.cls}" style="flex:${x.flex}"><div style="width:${x.fill}%"></div></div>`).join('')}</div>
      <div class="at-stepkey">${steps.map((x) => `<span class="${x.cls}" style="flex:${x.flex}"${x.tip ? ` title="${esc(x.tip)}"` : ''}>${x.label}</span>`).join('')}</div>
      ${extra.map((x) => `<div class="at-xset ${x.kind}"><span class="n">${esc(x.name)}${kindLabel(x)}</span>
        <div class="bar"><div style="width:${pct(x)}%"></div></div><span class="c"><b>${x.got}</b>/${x.total}</span></div>`).join('')}`;
  }

  function sectionHTML(g, width) {
    const s = stats(g);
    const recent = s.got.slice().sort((a, b) => (b.unlocked_at > a.unlocked_at ? 1 : -1));
    const locked = g.items.filter((a) => !a.unlocked_at);
    const last = recent[0];
    const inner = Math.max(200, width - 28);
    return `
      <div class="at-h"><span>Achievements</span><span class="at-via" title="These achievements are Prism Achievers' own set, not Steam's"><i class="at-mark"></i>Prism Achievers</span></div>
      <div class="at-box">
        ${last ? `<div class="at-latest" data-id="${esc(last.id)}">${icon(last)}<div><small>Latest · ${esc(when(last.unlocked_at))}</small><b>${esc(last.title)}</b></div></div>` : ''}
        <div class="at-sub">You've unlocked <b>${s.got.length}/${g.items.length}</b> (${s.pct}%) · <b>${s.pts}</b>/${s.total} pts${statusChip(g)}</div>
        ${setsBar(g) || `<div class="at-bar"><div style="width:${s.pct}%"></div></div>`}
        ${recent.length > 1 ? `<div class="at-icons">${iconRow(recent.slice(1), inner)}</div>` : ''}
        ${locked.length ? `<div class="at-label">Locked achievements</div><div class="at-icons">${iconRow(locked, inner)}</div>` : ''}
        <button class="at-btn">View My Achievements</button>
      </div>`;
  }

  // ---------------------------------------------------------------- hover details

  // Achievement types, same list as tags.py.
  const TAG_NAMES = { story: 'Main story', side: 'Side quest', missable: 'Missable', choice: 'Choice',
    collectible: 'Collectible', secret: 'Easter egg', luck: 'Luck', build: 'Build', difficulty: 'Difficulty',
    skill: 'Skill', no_hit: 'No hit', restriction: 'Restriction', speedrun: 'Speedrun', grind: 'Grind',
    playthrough: 'Playthrough' };

  function typeChips(a) {
    return (a.tags || []).length ? `<div class="at-tags">${a.tags.map((t) => `<span class="at-tg ${t}">${esc(TAG_NAMES[t] || t)}</span>`).join('')}</div>` : '';
  }

  function findItem(id) {
    const g = S.data[S.appid];
    return g && g.items.find((a) => a.id === id);
  }

  function tipHTML(a) {
    const rare = rarityName(a.rarity);
    return `<div class="at-tier" style="color:${TIER[a.tier] || '#ccc'}">${esc(a.tier_name).toUpperCase()} · ${a.points} PTS</div>
      <div class="t">${esc(a.title)}</div><div class="d">${esc(a.description)}</div>
      ${typeChips(a)}
      <div class="w">${a.unlocked_at ? (a.casual ? 'Casual · ' : '') + 'Unlocked ' + esc(when(a.unlocked_at)) : 'Locked'}${rare ? ' · ' + esc(rare) + ' (' + Number(a.rarity).toFixed(1) + '%)' : ''}</div>`;
  }

  function showTip(target) {
    const a = findItem(target.dataset.id);
    if (!a) return;
    if (!S.tip) { S.tip = document.createElement('div'); S.tip.className = 'at-tip'; document.body.appendChild(S.tip); }
    S.tip.innerHTML = tipHTML(a);
    const r = target.getBoundingClientRect(), t = S.tip.getBoundingClientRect();
    let x = r.left + r.width / 2 - t.width / 2, y = r.top - t.height - 8;
    if (y < 8) y = r.bottom + 8;
    x = Math.max(8, Math.min(x, innerWidth - t.width - 8));
    S.tip.style.left = x + 'px';
    S.tip.style.top = y + 'px';
  }

  function hideTip() { if (S.tip) { S.tip.remove(); S.tip = null; } }

  // ---------------------------------------------------------------- full list

  // The game's portrait art: Steam's own copy if the page has one, else its local cache, else the
  // store's. If none loads, our mark stands in.
  function capsuleUrls(appid) {
    const own = [...document.images].map((im) => im.currentSrc || im.src || '')
      .find((src) => src.indexOf('/' + appid + '/') !== -1 && /library_600x900|portrait/i.test(src));
    return [own,
      `https://steamloopback.host/assets/${appid}/library_600x900.jpg`,
      `https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/${appid}/library_600x900.jpg`,
      `https://cdn.cloudflare.steamstatic.com/steam/apps/${appid}/library_600x900.jpg`].filter(Boolean);
  }

  function loadFirst(img, urls) {
    const next = () => {
      const u = urls.shift();
      if (!u) { const ph = document.createElement('div'); ph.className = 'at-cap none'; ph.innerHTML = '<i></i>'; img.replaceWith(ph); return; }
      const probe = new Image();
      probe.onload = () => { img.src = u; };
      probe.onerror = next;
      probe.src = u;
    };
    next();
  }

  const KIND_TAG = {dlc: 'DLC', challenge: 'Challenge'};

  // Rows grouped by set (base game, each DLC, challenges), each in the set's own order: no split
  // into unlocked and locked, the filter does that.
  function groupsHTML(g, filter, query) {
    const q = (query || '').trim().toLowerCase();
    const show = (a) => (filter === 'all' || (filter === 'story' ? (a.tags || []).includes('story')
                                                                   : (filter === 'unlocked') === !!a.unlocked_at))
      && (!q || (a.title + ' ' + a.description).toLowerCase().includes(q));
    const sets = ((g.progress && g.progress.groups) || [{id: 'base', name: 'Base game', kind: 'base'}]).map((x) => ({...x, items: []}));
    const other = {id: '', name: 'Other', kind: 'other', items: []};
    for (const a of g.items) (sets.find((x) => x.id === a.group) || other).items.push(a);
    if (other.items.length) sets.push(other);
    const out = sets.map((x) => {
      const rows = x.items.filter(show);
      if (!rows.length) return '';
      const got = x.items.filter((a) => a.unlocked_at).length;
      const tag = KIND_TAG[x.kind] && !x.name.toLowerCase().includes(KIND_TAG[x.kind].toLowerCase()) ? `<em>${KIND_TAG[x.kind]}</em>` : '';
      return `<div class="at-gh ${x.kind}">${esc(x.name)}${tag}<span class="c">(${got}/${x.items.length})</span>
          <span class="at-gbar"><div style="width:${x.items.length ? Math.round(100 * got / x.items.length) : 0}%"></div></span></div>
        ${x.kind === 'base' ? baseParts(x.items, rows) : rows.map(rowHTML).join('')}`;
    }).join('');
    return out || '<div class="at-empty">No achievements match.</div>';
  }

  // The base set in two parts: what beats the game (the Main story ones), then what's also needed to master it.
  function baseParts(all, rows) {
    const story = (a) => a.type === 'progression' || a.type === 'win_condition';
    if (!all.some(story) || all.every(story)) return rows.map(rowHTML).join('');
    const prog = all.filter((a) => a.type === 'progression'), wins = all.filter((a) => a.type === 'win_condition');
    const rest = all.filter((a) => !story(a));
    const beat = {got: prog.filter((a) => a.unlocked_at).length + (wins.some((a) => a.unlocked_at) ? 1 : 0), total: prog.length + (wins.length ? 1 : 0)};
    const more = {got: rest.filter((a) => a.unlocked_at).length, total: rest.length};
    const part = (cls, title, tip, c, note, list) => list.length ? `<div class="at-part ${cls}" title="${esc(tip)}">${title}
        <span class="c">${c.got}/${c.total}</span>${note ? `<small>${note}</small>` : ''}</div>${list.map(rowHTML).join('')}` : '';
    return part('beat', 'To beat', 'Unlock all of these to beat the game', beat, wins.length > 1 ? 'one ending is enough' : '', rows.filter(story))
      + part('master', 'To master', 'Unlock these too, and every other achievement in the set, to master the game', more, '', rows.filter((a) => !story(a)));
  }

  function rowHTML(a) {
    const side = a.unlocked_at ? stamp(a) : '';
    const rare = rarityName(a.rarity);
    const rareLine = rare ? `<div>${esc(rare)} · ${Number(a.rarity).toFixed(1)}%</div>` : '';
    return `<div class="at-row t-${esc(a.tier)}${a.unlocked_at ? '' : ' locked'}${S.fresh.has(a.id) ? ' at-fresh' : ''}" data-row="${esc(a.id)}" style="--ring:${TIER[a.tier] || '#12a6c9'}">
      ${icon(a)}
      <div><div class="at-tier" style="color:${TIER[a.tier] || '#ccc'}">${esc(a.tier_name).toUpperCase()} · ${a.points} PTS</div>
      <div class="at-name">${esc(a.title)}</div>
      <div class="at-desc">${esc(a.description)}</div>${typeChips(a)}</div>
      <div class="at-side">${side}${rareLine}</div></div>`;
  }

  function metaHTML(g) {
    const s = stats(g);
    return `Achievements: ${s.got.length} / ${g.items.length}<span class="sep">|</span>Points: ${s.pts} / ${s.total}${statusChip(g) ? '<span class="sep">|</span>' + statusChip(g) : ''}`;
  }

  function cardHTML(g) {
    const s = stats(g);
    return `<div class="at-card-t">${s.got.length}/${g.items.length} achievements unlocked <span>(${s.pct}%)</span></div>
              ${setsBar(g) || `<div class="at-bar"><div style="width:${s.pct}%"></div></div>`}`;
  }

  // ---------------------------------------------------------------- Steam's popup, for ours

  // steam_notify.py has Steam show our unlocks (Big Picture, Steam Deck Game Mode). The badge's address ends with
  // "#pa=" and what we need here (tier, points, rarity): this finds that popup in whichever Steam window draws it,
  // and adds our look. It only adds classes and a few elements; Steam removes the popup as usual.
  const PA_MARK = '#pa=';
  const PA_COLOR = {silver: '#bed0dc', gold: '#f0c446', diamond: '#8cdcff', master: '#3cd682'};
  function decorateToasts() {
    for (const img of document.querySelectorAll('img[src*="#pa="]')) {
      const card = img.closest('[role="button"]') || img.closest('[role="alert"]') || img.parentElement;
      if (!card || card.dataset.pa) continue;
      let p = {};
      try { p = JSON.parse(decodeURIComponent(img.getAttribute('src').split(PA_MARK)[1] || '{}')); } catch (e) { continue; }
      ensureStyle();
      card.dataset.pa = '1';
      card.classList.add('pa-card', 'pa-' + (p.t || 'silver'));
      card.style.setProperty('--pa-c', PA_COLOR[p.t] || PA_COLOR.silver);
      card.style.setProperty('--pa-s', String(p.s || 0));
      if ((p.s || 0) > 0) card.classList.add('pa-glow');
      if (getComputedStyle(card).position === 'static') card.style.position = 'relative';
      const meta = document.createElement('div');
      meta.className = 'pa-meta';
      meta.innerHTML = `<span class="t">${esc(p.n || '')}${p.p ? ' · ' + esc(p.p) + ' PTS' : ''}</span>`
        + (p.rl ? `<span class="r${(p.s || 0) > 0 ? '' : ' plain'}">${esc(p.rl)} · ${esc(p.pct)}%</span>` : '');
      // Under the description, in the text column (the one without the badge); the description keeps one line.
      const col = [...card.children].find((c) => !c.contains(img) && !c.classList.contains('pa-meta')) || card;
      let leaf = col.lastElementChild;
      while (leaf && leaf.lastElementChild) leaf = leaf.lastElementChild;
      if (leaf && col !== card) leaf.classList.add('pa-clamp');
      if (col !== card) { col.style.minWidth = '0'; col.appendChild(meta); } else { meta.classList.add('pa-abs'); card.appendChild(meta); }
      if (p.t === 'master') {
        // The folded tile: the badge with the same margin on its right as on its left.
        const cr = card.getBoundingClientRect(), ir = (img.parentElement || img).getBoundingClientRect();
        if (cr.width && ir.width) card.style.setProperty('--pa-tile', Math.round(ir.right - cr.left + Math.max(6, ir.left - cr.left)) + 'px');
        for (let i = 0; i < 8; i++) {
          const sp = document.createElement('i');
          sp.className = 'pa-spark';
          sp.style.left = (8 + ((i * 37) % 86)) + '%';
          sp.style.top = (i % 2 ? 78 : 8) + '%';
          sp.style.animationDelay = (i * 0.23) + 's';
          card.appendChild(sp);
        }
      }
    }
  }
  const paObserver = new MutationObserver((ms) => {
    for (const m of ms) {
      if (m.type === 'attributes' ? (m.target.getAttribute('src') || '').includes(PA_MARK)
          : [...m.addedNodes].some((n) => n.nodeType === 1 && (n.matches('img[src*="#pa="]') || n.querySelector('img[src*="#pa="]')))) {
        decorateToasts();
        return;
      }
    }
  });
  paObserver.observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
  try { decorateToasts(); } catch (e) { /* nothing to style yet */ }

  // ---------------------------------------------------------------- Big Picture

  // Big Picture on Windows and Game Mode on a Steam Deck are the same window, laid out for a TV and a
  // controller: a game's page has tabs, and "Your Stuff" holds Steam's sections (Achievements, Trading
  // Cards, DLC, Media, My Review, Notes). Ours goes first there, the way Steam's own Achievements does.
  const isBigPicture = () => /big picture/i.test(document.title || '');
  const STUFF = /^(achievements|trading cards|dlc|downloadable content|media|screenshots|recordings|my review|notes|workshop|soundtracks?|guides)\b/i;

  // The Your Stuff tab's column: the parent of Steam's section panels. None when another tab is open.
  function stuffColumn() {
    for (const r of document.querySelectorAll('[role="region"]')) {
      if (S.el && S.el.contains(r)) continue;
      const h = r.querySelector('h2');
      if (h && STUFF.test((h.textContent || '').trim()) && r.getBoundingClientRect().width > innerWidth * 0.5) return r.parentElement;
    }
    return null;
  }

  function bpIcon(a, small) {
    const rare = rarityName(a.rarity);
    return `<div class="at-bp-ico${a.unlocked_at ? ' got' : ''}${small ? ' small' : ''}" tabindex="0" role="button" data-open="${esc(a.id)}" style="--ring:${TIER[a.tier] || '#12a6c9'}">
      ${icon(a)}<div class="txt"><b>${esc(a.title)}</b><span>${esc(a.description)}</span>
      <small>${a.unlocked_at ? 'Unlocked ' + esc(when(a.unlocked_at)) : esc(a.tier_name) + ' · ' + a.points + ' pts'}${rare ? ' · ' + esc(rare) : ''}</small></div></div>`;
  }

  function bpBar(pct) { return `<div class="at-bp-bar"><div style="width:${pct}%"></div></div>`; }

  function bpSectionHTML(g) {
    const s = stats(g);
    const recent = s.got.slice().sort((a, b) => (b.unlocked_at > a.unlocked_at ? 1 : -1));
    const locked = g.items.filter((a) => !a.unlocked_at);
    return `
      <h2 class="at-bp-h">Achievements<span class="at-via" title="Prism Achievers' own set: these aren't Steam achievements"><i class="at-mark"></i>Prism Achievers</span></h2>
      <div class="at-bp-box">
        <div class="at-bp-strip"><div class="n">You've unlocked ${s.got.length}/${g.items.length}<i> (${s.pct}%)</i> · ${s.pts}/${s.total} pts${statusChip(g)}</div>${bpBar(s.pct)}</div>
        <div class="at-bp-body">
          ${recent.length ? `<div class="at-bp-row">${recent.map((a) => bpIcon(a)).join('')}</div>` : ''}
          ${locked.length ? `<div class="at-bp-label">Locked Achievements</div><div class="at-bp-row">${locked.map((a) => bpIcon(a, true)).join('')}</div>` : ''}
        </div>
        <div class="at-bp-foot"><button class="at-bp-btn" data-open="">View My Achievements</button></div>
      </div>`;
  }

  // One row of the full list, laid out like Steam's: badge, name and description, then when, then how rare.
  function bpRowHTML(a) {
    const rare = rarityName(a.rarity);
    const d = a.unlocked_at ? new Date(a.unlocked_at) : null;
    const whenTxt = d ? 'Unlocked ' + d.toLocaleString(undefined, {year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'}) : '';
    return `<div class="at-bpl-r t-${esc(a.tier)}${a.unlocked_at ? ' got' : ' locked'}${S.fresh.has(a.id) ? ' at-fresh' : ''}" tabindex="0" style="--ring:${TIER[a.tier] || '#12a6c9'}">
      ${icon(a)}
      <div class="at-bpl-m"><h3>${esc(a.title)}<span class="at-tier" style="color:${TIER[a.tier] || '#ccc'}">${esc(a.tier_name).toUpperCase()} · ${a.points} PTS</span></h3>
        <p>${esc(a.description)}</p>${typeChips(a)}</div>
      ${whenTxt ? `<div class="at-bpl-when">${esc(whenTxt)}${a.casual ? '<span class="at-casual">Casual</span>' : ''}</div>` : ''}
      <div class="at-bpl-rare">${a.rarity != null ? `<b>${Number(a.rarity).toFixed(1)}%</b><small>${esc(rare || '')}</small>` : ''}</div></div>`;
  }

  // Each set (base game, DLC, challenges) with Steam's two headings: Unlocked (most recent first), then Locked.
  function bpGroupsHTML(g, filter, query) {
    const q = (query || '').trim().toLowerCase();
    const show = (a) => (filter === 'all' || (filter === 'story' ? (a.tags || []).includes('story')
                                                                   : (filter === 'unlocked') === !!a.unlocked_at))
      && (!q || (a.title + ' ' + a.description).toLowerCase().includes(q));
    const sets = ((g.progress && g.progress.groups) || [{id: 'base', name: g.name, kind: 'base'}]).map((x) => ({...x, items: []}));
    const other = {id: '', name: 'Other', kind: 'other', items: []};
    for (const a of g.items) (sets.find((x) => x.id === a.group) || other).items.push(a);
    if (other.items.length) sets.push(other);
    const many = sets.filter((x) => x.items.length).length > 1;
    const out = sets.map((x) => {
      const rows = x.items.filter(show);
      if (!rows.length) return '';
      const got = rows.filter((a) => a.unlocked_at).sort((a, b) => (b.unlocked_at > a.unlocked_at ? 1 : -1));
      const locked = rows.filter((a) => !a.unlocked_at);
      const tag = KIND_TAG[x.kind] && !x.name.toLowerCase().includes(KIND_TAG[x.kind].toLowerCase()) ? `<em>${KIND_TAG[x.kind]}</em>` : '';
      const all = x.items.filter((a) => a.unlocked_at).length;
      return (many ? `<div class="at-bpl-set ${x.kind}">${esc(x.name)}${tag}<span class="c">${all}/${x.items.length}</span></div>` : '')
        + (got.length ? `<div class="at-bpl-gh">Unlocked achievements (${got.length})</div>${got.map(bpRowHTML).join('')}` : '')
        + (locked.length ? `<div class="at-bpl-gh">Locked achievements (${locked.length})</div>${locked.map(bpRowHTML).join('')}` : '');
    }).join('');
    return out || '<div class="at-empty">No achievements match.</div>';
  }

  function bpProgHTML(g) {
    const s = stats(g);
    return `<div class="t">${s.got.length}/${g.items.length} achievements unlocked <i>(${s.pct}%)</i></div>${setsBar(g) || bpBar(s.pct)}`;
  }

  function openBpList(g) {
    closeModal();
    const m = document.createElement('div');
    m.className = 'at-modal-bp at-bpl';
    const story = g.items.some((a) => (a.tags || []).includes('story'));
    m.innerHTML = `<div class="at-bpl-bg"${S.hero ? ` style="background-image:url('${esc(S.hero)}')"` : ''}></div>
      <div class="at-bpl-in">
        <button class="at-bpl-back" title="Back (Esc)">‹ Back</button>
        <div class="at-bpl-head"><img class="at-cap" alt="">
          <div class="at-bpl-t"><div class="at-brand" title="Prism Achievers' own set: these aren't Steam achievements"><i class="at-mark"></i>Prism Achievers set</div>
            <h1>${esc(g.name)}</h1><div class="at-bpl-meta">${metaHTML(g)}</div>
            <div class="at-bpl-prog">${bpProgHTML(g)}</div></div></div>
        <div class="at-bpl-tools">
          <select class="at-filter"><option value="all">All Achievements</option><option value="unlocked">Unlocked</option><option value="locked">Locked</option>${story ? '<option value="story">Main story (to beat the game)</option>' : ''}</select>
          <input class="at-search" type="search" placeholder="Search..." spellcheck="false"></div>
        <div class="at-bpl-list">${bpGroupsHTML(g, 'all', '')}</div>
        ${g.credit ? `<div class="at-bpl-credit">Badge art: ${esc(g.credit)}, used with permission.</div>` : ''}
      </div>`;
    loadFirst(m.querySelector('.at-cap'), capsuleUrls(S.appid));
    const list = m.querySelector('.at-bpl-list'), filter = m.querySelector('.at-filter'), search = m.querySelector('.at-search');
    const refresh = () => { list.innerHTML = bpGroupsHTML(g, filter.value, search.value); };
    S.modalUpdate = (g2) => {
      if (!g2 || g2.appid !== g.appid) return;
      g = g2;
      const top = m.scrollTop;
      m.querySelector('.at-bpl-meta').innerHTML = metaHTML(g);
      m.querySelector('.at-bpl-prog').innerHTML = bpProgHTML(g);
      refresh();
      m.scrollTop = top;
    };
    filter.addEventListener('change', refresh);
    search.addEventListener('input', refresh);
    search.addEventListener('keydown', (e) => { if (e.key !== 'Escape') e.stopPropagation(); });
    m.querySelector('.at-bpl-back').addEventListener('click', closeModal);
    document.body.appendChild(m);
    S.modal = m;
    m.querySelector('.at-bpl-back').classList.add('at-gp');
    m.querySelector('.at-bpl-back').focus();
  }

  // Moving through our full list, one item at a time (the Back button, the filter, the search box, each row).
  function listItems() { return S.modal ? [...S.modal.querySelectorAll('.at-bpl-back,.at-filter,.at-search,.at-bpl-r')] : []; }
  function listMove(dir) {
    const items = listItems();
    let i = items.findIndex((x) => x.classList.contains('at-gp'));
    if (i < 0) i = items.indexOf(document.activeElement);
    const next = items[Math.max(0, Math.min(items.length - 1, i + dir))];
    if (!next) return;
    items.forEach((x) => x.classList.remove('at-gp'));
    next.classList.add('at-gp');
    if (next.tagName !== 'INPUT') next.focus({preventScroll: true});
    next.scrollIntoView({block: 'nearest'});
  }

  // Keyboard, while our full list is open: Esc closes it and stops there, so it doesn't also take Steam
  // back a page; the arrow keys move between the rows.
  function bpKeys(e) {
    if (!S.modal || !S.modal.classList.contains('at-bpl')) return;
    if (e.key === 'Escape' || e.key === 'Backspace' && e.target.tagName !== 'INPUT') {
      e.preventDefault(); e.stopPropagation(); closeModal(); return;
    }
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.target.tagName !== 'SELECT') {
      e.preventDefault(); e.stopPropagation(); listMove(e.key === 'ArrowDown' ? 1 : -1);
    }
  }
  window.addEventListener('keydown', bpKeys, true);

  // ---------------------------------------------------------------- the controller in Big Picture

  // Big Picture moves its controller focus only between the things Steam built itself, so it would skip
  // our section. Each press reaches the page as a "vgp_onbuttondown" event (then vgp_ondirection,
  // vgp_onok or vgp_oncancel) on whatever Steam has focused. We look at the presses on their way:
  //  - Down from the "Your stuff" tab, or Up from the top of the first section under ours, comes into ours
  //    instead of going past it;
  //  - inside ours, the d-pad moves between badges (rows: unlocked, locked, the button), A opens the list,
  //    B or leaving the top or bottom hands the controller back to Steam where it was;
  //  - while our full list is open, every press is ours: up and down move, A uses the filter, B closes.
  // Steam's focus stays where it was while we have the controller, so giving it back is just letting go.
  const PAD = {A: 1, B: 2, UP: 9, DOWN: 10, LEFT: 11, RIGHT: 12};
  S.nav = null;

  function navRows() {
    if (!S.el) return [];
    return [...S.el.querySelectorAll('.at-bp-row,.at-bp-foot')].map((r) => [...r.querySelectorAll('.at-bp-ico,.at-bp-btn')]).filter((r) => r.length);
  }
  function navItem() {
    const rows = navRows(), r = S.nav && rows[S.nav.row];
    return r ? r[Math.min(S.nav.col, r.length - 1)] : null;
  }
  function navShow() {
    if (!S.el) return;
    S.el.querySelectorAll('.at-gp').forEach((x) => x.classList.remove('at-gp'));
    const it = navItem();
    if (it) { it.classList.add('at-gp'); it.scrollIntoView({block: 'nearest', inline: 'nearest'}); }
  }
  function navEnter(from) {
    const rows = navRows();
    if (!rows.length) return false;
    S.nav = {row: from === 'above' ? 0 : rows.length - 1, col: 0, from};
    navShow();
    return true;
  }
  function navLeave() { S.nav = null; navShow(); }

  // The top row of the first section under ours: nothing focusable in that section sits above the target.
  function atTopOf(section, t) {
    if (!section || !section.contains(t)) return false;
    const top = t.getBoundingClientRect().top;
    const same = t.classList[0] ? ',.' + CSS.escape(t.classList[0]) : '';
    return ![...section.querySelectorAll('.Focusable,button,[tabindex]' + same)].some((x) => x !== t && !x.contains(t) && !t.contains(x)
      && x.getBoundingClientRect().height > 0 && x.getBoundingClientRect().bottom <= top + 1);
  }

  let eatUntil = 0;  // the follow-up events of a press we took (vgp_ondirection, vgp_onok, vgp_oncancel)
  function eat(e) { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation(); eatUntil = performance.now() + 120; }
  function padFollow(e) { if (performance.now() < eatUntil) { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation(); } }

  function onPad(e) {
    const b = e.detail && e.detail.button;
    if (!b || !isBigPicture()) return;
    // Our full list is open: it takes every press.
    if (S.modal && S.modal.classList.contains('at-bpl')) {
      if (![PAD.A, PAD.B, PAD.UP, PAD.DOWN, PAD.LEFT, PAD.RIGHT].includes(b)) return;
      eat(e);
      if (b === PAD.B) closeModal();
      else if (b === PAD.UP || b === PAD.DOWN) listMove(b === PAD.DOWN ? 1 : -1);
      else if (b === PAD.A) {
        const f = S.modal.querySelector('.at-filter.at-gp');
        if (f) { f.selectedIndex = (f.selectedIndex + 1) % f.options.length; f.dispatchEvent(new Event('change')); }
        if (S.modal.querySelector('.at-bpl-back.at-gp')) closeModal();
      }
      return;
    }
    if (!S.el || !S.el.isConnected || S.el.dataset.mode !== 'bp') { S.nav = null; return; }
    if (S.nav) {
      const rows = navRows(), n = S.nav;
      if (!rows.length) { navLeave(); return; }
      if (b === PAD.LEFT || b === PAD.RIGHT) {
        eat(e);
        const r = rows[n.row];
        n.col = Math.max(0, Math.min(r.length - 1, Math.min(n.col, r.length - 1) + (b === PAD.RIGHT ? 1 : -1)));
        navShow();
      } else if (b === PAD.UP || b === PAD.DOWN) {
        const dir = b === PAD.DOWN ? 1 : -1;
        if (rows[n.row + dir]) { eat(e); n.row += dir; navShow(); return; }
        // Off the edge: back to Steam. Going back the way we came in, Steam's focus is already there.
        if ((dir < 0) === (n.from === 'above')) eat(e);
        navLeave();
      } else if (b === PAD.A) {
        eat(e);
        openBpList(S.data[S.appid]);
      } else if (b === PAD.B) {
        eat(e);
        navLeave();
      } else {
        navLeave();
      }
      return;
    }
    const t = e.target;
    if (!t || !t.getAttribute) return;
    if (b === PAD.DOWN && t.getAttribute('role') === 'tab' && /yourstuff$/i.test(t.id || '')) {
      if (navEnter('above')) eat(e);
      return;
    }
    if (b === PAD.UP) {
      const first = [...S.el.parentElement.children].find((c) => c !== S.el && c.getBoundingClientRect().height > 0);
      if (atTopOf(first, t) && navEnter('below')) eat(e);
    }
  }
  window.addEventListener('vgp_onbuttondown', onPad, true);
  for (const n of ['vgp_ondirection', 'vgp_onok', 'vgp_oncancel']) window.addEventListener(n, padFollow, true);


  function openModal(g) {
    closeModal();
    hideTip();
    const m = document.createElement('div');
    m.className = 'at-modal';
    m.innerHTML = `<div class="at-sheet">
      <div class="at-sheet-head">
        <div class="at-art-bg"${S.hero ? ` style="background-image:url('${esc(S.hero)}')"` : ''}></div>
        <div class="at-top">
          <img class="at-cap" alt="">
          <div class="at-titles">
            <div class="at-brand" title="Prism Achievers' own set: these aren't Steam achievements"><i class="at-mark"></i>Prism Achievers set</div>
            <h2>${esc(g.name)}</h2>
            <div class="at-meta">${metaHTML(g)}</div>
            <div class="at-card">${cardHTML(g)}</div>
          </div>
        </div>
      </div>
      <div class="at-tools">
        <select class="at-filter"><option value="all">All Achievements</option><option value="unlocked">Unlocked</option><option value="locked">Locked</option>${g.items.some((a) => (a.tags || []).includes('story')) ? '<option value="story">Main story (to beat the game)</option>' : ''}</select>
        <input class="at-search" type="search" placeholder="Search..." spellcheck="false">
      </div>
      <div class="at-groups">${groupsHTML(g, 'all', '')}</div>
      ${g.credit ? `<div class="at-credit">Badge art: ${esc(g.credit)}, used with permission.</div>` : ''}
    </div>`;
    m.insertAdjacentHTML('beforeend', '<button class="at-close" title="Close">×</button>');
    loadFirst(m.querySelector('.at-cap'), capsuleUrls(S.appid));
    const list = m.querySelector('.at-groups'), filter = m.querySelector('.at-filter'), search = m.querySelector('.at-search');
    const refresh = () => { list.innerHTML = groupsHTML(g, filter.value, search.value); };
    // New data while the list is open (an achievement just unlocked): update it in place, keeping the
    // scroll position, the filter and the search; what just unlocked glows for a moment.
    S.modalUpdate = (g2) => {
      if (!g2 || g2.appid !== g.appid) return;
      g = g2;
      const sheet = m.querySelector('.at-sheet'), top = sheet.scrollTop;
      m.querySelector('.at-meta').innerHTML = metaHTML(g);
      m.querySelector('.at-card').innerHTML = cardHTML(g);
      refresh();
      sheet.scrollTop = top;
    };
    filter.addEventListener('change', refresh);
    search.addEventListener('input', refresh);
    // Steam takes keys for its own shortcuts; typing in our search box stays ours.
    search.addEventListener('keydown', (e) => { if (e.key !== 'Escape') e.stopPropagation(); });
    m.addEventListener('click', (e) => {
      if (e.target === m || e.target.closest('.at-close')) closeModal();
    });
    document.body.appendChild(m);
    S.modal = m;
  }

  function closeModal() { if (S.modal) { S.modal.remove(); S.modal = null; } S.modalUpdate = null; }

  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && S.modal && !S.modal.classList.contains('at-bpl')) closeModal(); }, true);

  // ---------------------------------------------------------------- placing it

  function render() {
    const appid = currentAppId();
    if (!appid) {
      if (S.el) { S.el.remove(); S.el = null; }
      closeModal();
      hideTip();
      S.appid = null;
      return;
    }
    const g = S.data[appid];
    ensureStyle();
    if (isBigPicture()) { renderBigPicture(appid, g); return; }
    if (S.el && S.el.dataset.mode === 'bp') { S.el.remove(); S.el = null; }
    const heading = steamHeading();
    const col = heading ? columnOf(heading) : null;
    const width = col ? col.getBoundingClientRect().width : 320;
    const sig = appid + ':' + Math.round(width / (ICON + GAP)) + ':' + JSON.stringify(g.items.map((a) => a.unlocked_at));
    if (!S.el) {
      S.el = document.createElement('div');
      S.el.className = 'at-section';
      S.el.addEventListener('click', (e) => {
        if (e.target.closest('.at-btn') || e.target.closest('.at-icons') || e.target.closest('.at-latest')) {
          openModal(S.data[S.appid]);
        }
      });
      S.el.addEventListener('mouseover', (e) => {
        const t = e.target.closest('[data-id]');
        if (t) showTip(t);
      });
      S.el.addEventListener('mouseout', (e) => {
        const t = e.target.closest('[data-id]');
        if (t && !t.contains(e.relatedTarget)) hideTip();
      });
    }
    if (S.appid !== appid || S.sig !== sig) {
      S.el.innerHTML = sectionHTML(g, width);
      S.el.dataset.adopted = '';
      S.appid = appid;
      S.sig = sig;
    }
    const behind = !S.modal && steamPopupOpen();
    S.el.classList.toggle('at-behind', behind);
    if (behind) hideTip();
    if (col) {
      S.el.classList.remove('at-floating');
      if (S.el.parentElement !== col || col.firstElementChild !== S.el) col.insertBefore(S.el, col.firstChild);
      if (!S.el.dataset.adopted) adopt(heading);
    } else {
      S.el.classList.add('at-floating');
      if (S.el.parentElement !== document.body) document.body.appendChild(S.el);
    }
  }

  function renderBigPicture(appid, g) {
    if (S.el && S.el.dataset.mode !== 'bp') { S.el.remove(); S.el = null; }
    hideTip();
    const col = stuffColumn();
    if (!col) { if (S.el) S.el.remove(); S.nav = null; S.appid = appid; return; }
    const sig = 'bp:' + appid + ':' + JSON.stringify(g.items.map((a) => a.unlocked_at));
    if (!S.el) {
      S.el = document.createElement('div');
      S.el.className = 'at-bp';
      S.el.dataset.mode = 'bp';
      S.el.setAttribute('role', 'region');
      const open = (e) => { if (e.target.closest('[data-open]')) openBpList(S.data[S.appid]); };
      S.el.addEventListener('click', open);
      S.el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(e); } });
    }
    if (S.appid !== appid || S.sig !== sig) {
      if (S.appid !== appid) S.nav = null;
      S.el.innerHTML = bpSectionHTML(g);
      S.appid = appid;
      S.sig = sig;
      navShow();
    }
    if (S.el.parentElement !== col || col.firstElementChild !== S.el) col.insertBefore(S.el, col.firstChild);
  }

  // One of Steam's own pop-ups is open (a trading card, a screenshot, a dialog): our section goes behind it,
  // so it hides until the pop-up closes. Our own full list isn't one of these.
  const STEAM_POPUPS = '[role="dialog"],[aria-modal="true"],.FullModalOverlay,.ModalPosition,.ModalOverlayContent';
  function steamPopupOpen() {
    for (const e of document.querySelectorAll(STEAM_POPUPS)) {
      if ((S.el && S.el.contains(e)) || (S.modal && S.modal.contains(e))) continue;
      const r = e.getBoundingClientRect();
      if (r.width * r.height > innerWidth * innerHeight * 0.15 && getComputedStyle(e).visibility !== 'hidden') return true;
    }
    return false;
  }

  // Takes everything we added out of the page: the section, the full list, the tooltip, our styles.
  function removeAll() {
    clearInterval(S.timer);
    window.removeEventListener('keydown', bpKeys, true);
    paObserver.disconnect();
    window.removeEventListener('vgp_onbuttondown', onPad, true);
    for (const n of ['vgp_ondirection', 'vgp_onok', 'vgp_oncancel']) window.removeEventListener(n, padFollow, true);
    closeModal();
    hideTip();
    if (S.el) { S.el.remove(); S.el = null; }
    const st = document.getElementById('at-style');
    if (st) st.remove();
    delete window.__atPanel;
  }

  window.__atPanel = {
    version: '__AT_VERSION__',
    setData(d) {
      const before = new Set();
      for (const g of Object.values(S.data || {})) for (const a of g.items || []) if (a.unlocked_at) before.add(g.appid + '/' + a.id);
      S.data = d || {}; S.sig = ''; S.ping = Date.now();
      S.fresh = new Set();
      if (before.size || Object.keys(S.data).length) {
        for (const g of Object.values(S.data)) for (const a of g.items || []) {
          if (a.unlocked_at && before.size && !before.has(g.appid + '/' + a.id)) S.fresh.add(a.id);
        }
      }
      render();
      if (S.modalUpdate && S.appid) S.modalUpdate(S.data[S.appid]);
      S.fresh = new Set();
    },
    ping() { S.ping = Date.now(); },
    remove: removeAll,
    state() {
      return {appid: S.appid, placed: !S.el || !S.el.isConnected ? 'none' : S.el.dataset.mode === 'bp' ? 'bigpicture'
                : S.el.classList.contains('at-floating') ? 'floating' : 'column',
              adopted: !!(S.el && S.el.dataset.adopted)};
    },
  };
  S.timer = setInterval(() => {
    if (Date.now() - S.ping > ORPHAN_MS) { removeAll(); return; }
    try { decorateToasts(); } catch (e) { /* a popup closing */ }
    try { render(); } catch (e) { /* the page is changing; next tick */ }
  }, 1000);
})();
