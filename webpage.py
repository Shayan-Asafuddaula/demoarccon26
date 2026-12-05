# webpage.py
# The control page, served by main.py. It is one self-contained string
# (no outside fonts or scripts), so it works even on a hotspot with no internet.
# It is a raw string so the JavaScript escapes (\u2659 and so on) stay intact.

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wizard Chess robot</title>
<style>
:root{--bg:#EDF1F4;--ink:#14202B;--muted:#586976;--panel:#FFFFFF;--line:#D1DBE1;
--light:#DDE7EB;--dark:#86A1B0;--go:#1B8359;--warn:#B06F00;--stop:#C23B3B}
@media (prefers-color-scheme:dark){:root{--bg:#0F1A22;--ink:#E8EFF3;--muted:#98A9B5;
--panel:#16252F;--line:#2B3F4C;--light:#3C5262;--dark:#25384A;--go:#3DBE8B;--warn:#E3A93A;--stop:#E26B6B}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:520px;margin:0 auto;padding:16px}
h1{font:700 22px/1.2 Georgia,"Times New Roman",serif;margin:4px 0 14px;display:flex;align-items:center;justify-content:space-between}
h2{font:700 15px/1.2 system-ui,sans-serif;margin:0 0 10px}
.dot{width:12px;height:12px;border-radius:50%;background:var(--stop)}
.dot.on{background:var(--go)}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:12px}
.hero{display:flex;gap:16px;align-items:center}
.file{display:flex;flex-direction:column;border:1px solid var(--line);flex:none}
.sq{width:68px;height:68px;display:flex;align-items:center;justify-content:center;font-size:42px;position:relative;line-height:1}
.sq:nth-child(odd){background:var(--light)}
.sq:nth-child(even){background:var(--dark)}
.sq small{position:absolute;left:5px;top:3px;font-size:12px;color:var(--ink);opacity:.75}
.sq.target{outline:4px solid var(--warn);outline-offset:-4px}
.who{font:700 24px/1.2 Georgia,"Times New Roman",serif}
.sub{color:var(--muted);font-size:14px;margin-top:2px}
.status{margin-top:10px;font-weight:600}
.status.ready{color:var(--go)}
.status.moving{color:var(--warn)}
.status.bad{color:var(--stop)}
.row{display:flex;gap:8px;flex-wrap:wrap}
.row+.row{margin-top:8px}
button{flex:1;min-height:48px;padding:10px 16px;border-radius:8px;border:1px solid var(--line);
background:var(--panel);color:var(--ink);font:600 16px system-ui,sans-serif;cursor:pointer}
button.go{background:var(--go);border-color:var(--go);color:#fff}
button.stop{background:var(--stop);border-color:var(--stop);color:#fff}
button:disabled{opacity:.4;cursor:not-allowed}
button:focus-visible{outline:3px solid var(--warn);outline-offset:2px}
#msg{min-height:1.4em;margin:10px 0 0;font-size:14px;color:var(--muted)}
dl{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin:0;font-size:14px}
dt{color:var(--muted)}
dd{margin:0;word-break:break-all}
ul{list-style:none;margin:0;padding:0;font-size:14px;max-height:230px;overflow:auto}
li{padding:6px 0;border-top:1px solid var(--line)}
li:first-child{border-top:0}
li span{color:var(--muted);margin-right:8px}
</style>
</head>
<body>
<main>
<h1>Wizard Chess robot <span class="dot" id="dot" title="Connection to the robot"></span></h1>

<section class="panel hero">
  <div class="file" id="file"></div>
  <div>
    <div class="who" id="who">Waiting for a card</div>
    <div class="sub" id="sub">Put the robot on the a2 card to give it a piece.</div>
    <div class="status" id="status"></div>
  </div>
</section>

<section class="panel">
  <div class="row" id="buttons"></div>
  <div class="row">
    <button class="stop" id="stopBtn">Stop</button>
    <button id="resetBtn">Reset piece</button>
  </div>
  <p id="msg"></p>
</section>

<section class="panel">
  <h2>Robot details</h2>
  <dl>
    <dt>Speed</dt><dd id="speed">-</dd>
    <dt>Left reader</dt><dd id="left">-</dd>
    <dt>Right reader</dt><dd id="right">-</dd>
    <dt>Wi-Fi signal</dt><dd id="rssi">-</dd>
    <dt>Running for</dt><dd id="up">-</dd>
  </dl>
</section>

<section class="panel">
  <h2>What the robot has done</h2>
  <ul id="log"></ul>
</section>
</main>

<script>
var WHITE = {K:"\u2654", Q:"\u2655", R:"\u2656", B:"\u2657", N:"\u2658", P:"\u2659"};
var BLACK = {K:"\u265A", Q:"\u265B", R:"\u265C", B:"\u265D", N:"\u265E", P:"\u265F"};
var built = false;

function $(id) { return document.getElementById(id); }

function build(track) {
  var file = $("file"), buttons = $("buttons");
  file.innerHTML = "";
  buttons.innerHTML = "";
  // furthest square at the top, like looking down the board from white's side
  track.slice().reverse().forEach(function (sq) {
    var d = document.createElement("div");
    d.className = "sq";
    d.id = "sq-" + sq;
    var label = document.createElement("small");
    label.textContent = sq;
    var piece = document.createElement("span");
    d.appendChild(label);
    d.appendChild(piece);
    file.appendChild(d);
  });
  track.slice(1).forEach(function (sq) {
    var b = document.createElement("button");
    b.className = "go";
    b.id = "go-" + sq;
    b.textContent = "Go to " + sq;
    b.onclick = function () { send("/go?to=" + sq); };
    buttons.appendChild(b);
  });
  built = true;
}

function glyph(id) {
  if (!id) return "";
  var set = id.charAt(0) === id.charAt(0).toUpperCase() ? WHITE : BLACK;
  return set[id.charAt(0).toUpperCase()] || "";
}

function clock(s) {
  var m = Math.floor(s / 60);
  return m + " min " + (s % 60) + " s";
}

function render(s) {
  if (!built) build(s.track);
  $("dot").className = "dot on";

  $("who").textContent = s.piece || "Waiting for a card";
  $("sub").textContent = s.piece
    ? "Piece " + s.piece_id + ", assigned when it read the " + s.start_square + " card"
    : "Put the robot on the a2 card to give it a piece.";
  $("status").textContent = s.status;
  $("status").className = "status " + (s.tone || "");

  s.track.forEach(function (sq) {
    var tile = $("sq-" + sq);
    tile.querySelector("span").textContent = (s.square === sq) ? glyph(s.piece_id) : "";
    tile.className = "sq" + (s.target === sq ? " target" : "");
    var go = $("go-" + sq);
    if (go) go.disabled = s.moving || !s.piece;
  });
  $("stopBtn").disabled = !s.moving;

  $("speed").textContent = s.speed + " percent";
  $("left").textContent = s.left;
  $("right").textContent = s.right;
  $("rssi").textContent = (s.rssi === null) ? "unknown" : s.rssi + " dBm";
  $("up").textContent = clock(s.uptime);

  var log = $("log");
  log.innerHTML = "";
  s.log.forEach(function (e) {
    var li = document.createElement("li");
    var t = document.createElement("span");
    t.textContent = clock(e[0]);
    li.appendChild(t);
    li.appendChild(document.createTextNode(e[1]));
    log.appendChild(li);
  });
}

function refresh() {
  fetch("/status").then(function (r) { return r.json(); }).then(render).catch(function () {
    $("dot").className = "dot";
    $("status").textContent = "Lost connection to the robot. Is it still on the same Wi-Fi?";
    $("status").className = "status bad";
  });
}

function send(path) {
  fetch(path).then(function (r) { return r.json(); }).then(function (j) {
    $("msg").textContent = j.message;
    refresh();
  }).catch(function () {
    $("msg").textContent = "Could not reach the robot.";
  });
}

$("stopBtn").onclick = function () { send("/stop"); };
$("resetBtn").onclick = function () { send("/reset"); };
refresh();
setInterval(refresh, 500);
</script>
</body>
</html>
"""
