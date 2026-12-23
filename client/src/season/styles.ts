export const seasonStyles = `
.ks-season{--ink:#ecf5ff;--faint:#b0c7e5;--line:#97d1ff29;--gold:#ffdb54;--aqua:#67f6df;
  font:500 clamp(12px,min(1.25vw,2.05vh),20px)/1.45 "PingFang SC","Microsoft YaHei",sans-serif;
  position:absolute;inset:4% 5%;display:grid;grid-template: auto minmax(0,1fr) auto / 9.4em minmax(0,1fr);
  overflow:hidden;color:var(--ink);background:radial-gradient(ellipse at 85% 10%,#21528266,transparent 60%),#0c1b31;
  box-shadow:0 1.2em 4em #020c20aa;border:1px solid #80beff70;border-radius:1em;isolation:isolate}
.ks-season *{box-sizing:border-box}
.ks-season :is(h2,h3,p){margin:0}
.ks-season h2{font-size:1.4em;line-height:1.2;letter-spacing:.03em}
.ks-season h3{font-size:1.08em;line-height:1.35}
.ks-season button,.ks-season input{font:inherit;color:inherit;border:0}
.ks-season button{font-weight:700;background:#27466c;cursor:pointer;border-radius:.5em;white-space:nowrap;
 padding:.48em .85em;line-height:1.35;transition:background .12s,filter .12s;touch-action:manipulation}
.ks-season button:hover:enabled{filter:brightness(1.22)}
.ks-season button:active:enabled{transform:translateY(1px)}
.ks-season button:focus-visible{outline:.15em solid white;outline-offset:-.15em}
.ks-season button:disabled{opacity:.5;cursor:default}
.ks-season[aria-busy=true] :is(main,nav,footer){pointer-events:none;opacity:.78}
.ks-season button[data-active=true]{background:#6cf5dc;color:#071e38}
.ks-season button.ks-action{background:var(--gold);color:#142743;box-shadow:inset 0 -.14em #edac2a}
.ks-season :is(main,nav){overflow:auto;overscroll-behavior:contain;scrollbar-width:thin;scrollbar-color:#548bc5 #0e1e34}
.ks-season :is(header,footer,.ks-row,.ks-season-tools){display:flex;align-items:center;gap:.65em}
.ks-season header,.ks-season footer{grid-column:1/-1;padding:.8em 1.2em}
.ks-season header{background:linear-gradient(115deg,#235cae 0 19%,#153c78 19.1%,#112c52 69%);border-bottom:1px solid var(--line)}
.ks-season header h2{font-style:italic;font-size:1.5em;text-shadow:0 2px #042554}
.ks-season header h2:before{content:"";display:inline-block;width:.65em;height:.8em;transform:skew(-20deg);
 margin-right:.45em;background:linear-gradient(90deg,#ffcb32 0 43%,transparent 43% 61%,#fff 61%)}
.ks-season header .ks-coins{font:bold 1.15em/1.4 system-ui;color:var(--gold)}
.ks-season nav{padding:.7em .5em;border-right:1px solid var(--line);background:#0b182ded}
.ks-season nav button{display:flex;align-items:center;gap:.65em;width:100%;margin-bottom:.35em;text-align:left;
  background:transparent;color:var(--faint);padding:.63em .65em}
.ks-season nav button:hover:enabled{background:#294979}
.ks-season nav button[data-active=true]{background:linear-gradient(100deg,#1e67ce,#215296);box-shadow:inset .22em 0 #7ffeff;color:#fff}
.ks-season nav button small{font:bold .82em system-ui;opacity:.73}
.ks-season main{padding:1.1em 1.25em;min-height:0}
.ks-season .ks-top{display:flex;justify-content:space-between;gap:.7em;align-items:center;flex-wrap:wrap;margin-bottom:.8em}
.ks-season .ks-title{display:grid;gap:.32em}
.ks-season .ks-grow{flex:1;min-width:0}
.ks-season .ks-season-tools{flex-wrap:wrap;margin:.75em 0}
.ks-season .ks-meta{font-size:.88em;color:var(--faint)}
.ks-season .ks-highlight{color:var(--aqua);font-weight:700}
.ks-season .ks-warn{color:#ffb3a9}
.ks-season .ks-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(21em,100%),1fr));gap:.68em;margin:.8em 0}
.ks-season .ks-card{padding:.8em 1em;border-radius:.58em;background:linear-gradient(118deg,#1e3c60,#162d4b);
  border:1px solid var(--line);display:flex;flex-direction:column;gap:.48em;overflow-wrap:anywhere}
.ks-season .ks-card.ks-live{border-color:#55ddc780;background:linear-gradient(120deg,#174562,#183453)}
.ks-season .ks-card.ks-banner{background:linear-gradient(116deg,#155d99,#103869);margin-bottom:.85em}
.ks-season .ks-card.ks-done{background:#112b42}
.ks-season .ks-card .ks-row:last-child{margin-top:auto}
.ks-season .ks-row{justify-content:space-between;flex-wrap:wrap}
.ks-season progress{width:100%;height:.52em;border:0;border-radius:.5em;overflow:hidden;background:#091c32;accent-color:var(--aqua)}
.ks-season progress::-webkit-progress-bar{background:#091c32}
.ks-season progress::-webkit-progress-value{background:linear-gradient(90deg,#3098ff,#62efd9);border-radius:.5em}
.ks-season .ks-loot{display:flex;align-items:center;gap:.5em;flex-wrap:wrap}
.ks-season .ks-good{display:inline-flex;align-items:center;gap:.45em;min-width:0;font-size:.93em}
.ks-season .ks-art{display:grid;place-items:center;flex:0 0 auto;background:#102543;border-radius:.4em;width:3em;height:2.6em;
 color:#8dd7ff;border:1px solid var(--line)}
.ks-season .ks-art canvas,.ks-season .ks-art svg{width:95%;height:95%;object-fit:contain}
.ks-season .ks-art svg{width:78%}
.ks-season .ks-tabs{display:flex;gap:.45em;flex-wrap:wrap;margin:.7em 0}
.ks-season footer{background:#0c192c;border-top:1px solid var(--line);font-size:.93em}
.ks-season footer span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ks-season .ks-crane{margin:auto;max-width:min(100%,126vh)}
.ks-season .ks-crane canvas{width:100%;max-height:59vh;object-fit:contain;border-radius:.8em;background:#153057}
.ks-season .ks-crane .ks-season-tools{justify-content:center}
@media (max-width:780px),(max-height:490px){
 .ks-season{inset:1%;grid-template-columns:8.4em minmax(0,1fr)}
 .ks-season header,.ks-season footer{padding:.4em .65em}
 .ks-season header .ks-meta{display:none}
 .ks-season main{padding:.7em}
 .ks-season nav button{padding:.45em}
}
@media (max-aspect-ratio:1/1){
 .ks-season{grid-template: auto auto minmax(0,1fr) auto / 100%;inset:1.5%}
 .ks-season nav{display:flex;overflow-x:auto;padding:.3em}
 .ks-season nav button{width:auto;margin:0}
 .ks-season nav button small,.ks-season header .ks-meta{display:none}
}
`;
