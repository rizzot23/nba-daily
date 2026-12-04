/* 一球不落 · 正文朗读（Web Speech API，纯前端，无音频文件）
 *
 * 只挂在英语、文摘的最新两期正文页上（site_build.py 里控制），别全站铺开。
 *
 * 三个现实约束，改代码前先看清楚：
 * 1. 浏览器不让「点一次读完整篇」——Chrome 对超长 utterance 会中途断掉，
 *    所以这里按句子切成小块、一句一句 chain 着播（onend 里递下一句）。
 * 2. iOS Safari 必须在用户手势里启动第一次 speak，之后的链式调用才被允许；
 *    所以点击入口只有按钮，不要做成自动播放。
 * 3. 锁屏、切后台、来电都会停，这是 Web Speech 的硬限制，页面上写清楚，
 *    别让读者以为是卡了。
 *
 * 高亮用 outline 而不是 background：正文块是 samples 里的内联样式富文本，
 * 块自己带 background，类选择器的背景色压不过内联样式。
 */
(function () {
  'use strict';

  var synth = window.speechSynthesis;
  var bar = document.querySelector('[data-read-bar]');
  var note = document.querySelector('[data-read-note]');
  var body = document.querySelector('.article-body');
  if (!bar || !body) return;

  /* 按钮默认是 hidden 的，能力确认之后才显示（12-05 用户实测微信里只有
     「朗读全文」、点了没反应）：微信内置浏览器（安卓 X5 / iOS WKWebView）
     多半没有 speechSynthesis，脚本原来在这里直接 return，可 HTML 里的按钮
     还在——一个永远点不动的死按钮比没有更糟。 */
  if (!synth || !window.SpeechSynthesisUtterance) {
    if (note && /MicroMessenger/i.test(navigator.userAgent)) {
      note.textContent = '微信内置浏览器不能朗读。点右上角「…」，选「在浏览器打开」就能听。';
      note.classList.add('warn');
      note.hidden = false;
    }
    return;
  }
  bar.hidden = false;
  if (note) note.hidden = false;

  var mainBtn = bar.querySelector('[data-read-main]');
  var enBtn = bar.querySelector('[data-read-en]');
  var stopBtn = bar.querySelector('[data-read-stop]');
  var status = bar.querySelector('[data-read-status]');

  // 视作「一段」的块级元素；span/strong/code 这类行内元素不单独成段
  var BLOCK = {
    P: 1, DIV: 1, H2: 1, H3: 1, H4: 1, H5: 1, LI: 1,
    BLOCKQUOTE: 1, SECTION: 1, TD: 1, UL: 1, OL: 1, FIGURE: 1
  };

  var CJK = /[\u4e00-\u9fff]/;

  /* 手机上最常见的失败：安卓 Chrome 的 Web Speech 用的是**系统** TTS 引擎，
     中文语音包不是默认装的（英文是）。引擎没有 zh 音色时，utt.lang='zh-CN'
     要么直接报错、要么一声不出，结果就是「点了朗读只有英文」。
     网页没法替用户装语音包，只能把原因说清楚、别静默跳过。 */
  var ZH_SHORT = '中文语音不可用：这台设备没装中文语音数据，只能读英文。';
  var ZH_STEPS = ' 安卓：设置 → 系统 → 语言和输入法 → 文字转语音输出 → ' +
                 '安装「中文（简体）」语音数据；iPhone：设置 → 辅助功能 → 朗读内容 → 语音。';
  var SILENT_HINT = '这个浏览器读不出声音。换 Safari 或 Chrome 打开这一页试试。';

  /* ---------------------------------------------------------------- 取文 */

  // 块元素自己直接挂着的文字（不含块级子元素里的）
  function inlineText(node) {
    var t = '';
    for (var i = 0; i < node.childNodes.length; i++) {
      var c = node.childNodes[i];
      if (c.nodeType === 3) t += c.nodeValue;
      // 前后补空格：「passes」和「词义」是两个 span，直接拼会变成「passes词义」
      else if (c.nodeType === 1 && !BLOCK[c.tagName]) t += ' ' + c.textContent + ' ';
    }
    return t.replace(/\s+/g, ' ').trim();
  }

  // 只收「叶子块」：有块级子元素就往下走，避免父 div 把子 div 的文字重复收一遍
  function collect(root) {
    var out = [];
    (function walk(el) {
      var kids = el.children;
      for (var i = 0; i < kids.length; i++) {
        var node = kids[i];
        if (!BLOCK[node.tagName]) continue;
        var nested = false;
        for (var j = 0; j < node.children.length; j++) {
          if (BLOCK[node.children[j].tagName]) { nested = true; break; }
        }
        if (nested) {
          // 「短语 + 标签」写在父 div、解释在内层 div（文摘的标题解析就是这样）。
          // 直接往里走会把短语丢掉，听的人不知道在讲哪个词，所以先收父级的行内文字。
          var inl = inlineText(node);
          if (inl) out.push({ el: node, text: inl });
          walk(node);
          continue;
        }
        var text = (node.textContent || '').replace(/\s+/g, ' ').trim();
        if (text) out.push({ el: node, text: text });
      }
    })(root);
    return out;
  }

  // 语言判断看字母数而不是「有没有中文」：中文解读里常夹英文术语，
  // 那种句子的主干仍是中文，该用中文音色念。
  function langOf(t) {
    var cjk = (t.match(/[\u4e00-\u9fff]/g) || []).length;
    var latin = (t.match(/[A-Za-z]/g) || []).length;
    return (latin > cjk * 1.2 && latin > 24) ? 'en' : 'zh';
  }

  // 切句再合并：一次念太长会被浏览器截断，太碎又会变成机器人断句
  function chunk(text, lang) {
    var re = lang === 'en' ? /[^.!?]+[.!?]*\s*/g : /[^。！？；]+[。！？；]?/g;
    var parts = text.match(re) || [text];
    var max = lang === 'en' ? 220 : 110;
    var out = [];
    var buf = '';
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (buf && (buf.length + p.length) > max) { out.push(buf.trim()); buf = ''; }
      buf += p;
    }
    if (buf.trim()) out.push(buf.trim());
    return out.filter(function (s) { return s.length > 1; });
  }

  // 稿件开头是刊头（「球不落 ｜ 每日篮球英语 · 第 009 期」）、文摘还多一行
  // 「原文：标题 ｜ 作者 ｜ 日期 + 链接」。这些念出来像机器报幕，直接跳过；
  // 正文里出现裸链接也一样，读 URL 最毁听感。
  function isNoise(t) {
    var s = t.replace(/https?:\/\/\S+/g, '').trim();
    if (!s) return true;
    if (/第\s*\d+\s*期/.test(t)) return true;
    if (/^(球不落|一球不落)/.test(s)) return true;
    if (/^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日[\s·｜|]*$/.test(s)) return true;
    if (/^原文[:：]/.test(s)) return true;
    // KEY PHRASES / TITLE DECODE 这类全大写小标：用中文音色念更别扭，不读
    if (/^[A-Z0-9 ·&'\/\-]{3,24}$/.test(t)) return true;
    // 「标题解析 · TITLE DECODE」这种中英双写的小标同理，念完下一句又是它
    if (/·\s*[A-Z0-9 &'\/\-]{3,}$/.test(t)) return true;
    return false;
  }

  function clean(t) {
    return t.replace(/https?:\/\/\S+/g, '')
            .replace(/^[·•\-–—]\s*/, '')
            .replace(/\s+/g, ' ').trim();
  }

  var blocks = collect(body).filter(function (b) { return !isNoise(b.text); });
  blocks.forEach(function (b) { b.text = clean(b.text); });
  if (!blocks.length) return;

  var hasEn = false;
  var units = [];
  blocks.forEach(function (b) {
    var lang = langOf(b.text);
    if (lang === 'en') hasEn = true;
    chunk(b.text, lang).forEach(function (t) {
      units.push({ text: t, lang: lang, el: b.el });
    });
  });
  if (!units.length) return;

  /* ---------------------------------------------------------------- 音色 */

  var voices = [];
  function loadVoices() { voices = synth.getVoices() || []; }
  loadVoices();
  if (typeof synth.onvoiceschanged !== 'undefined') {
    synth.onvoiceschanged = loadVoices;
  }
  // 安卓 Chrome 上 getVoices() 第一次经常返回空数组，voiceschanged 又未必触发；
  // 不多补几次的话，pickVoice 一直拿 null，只能任引擎自己挑音色。
  [120, 400, 1200, 3000].forEach(function (ms) { setTimeout(loadVoices, ms); });

  function voiceHas(re) {
    for (var i = 0; i < voices.length; i++) {
      if (re.test(voices[i].lang || '')) return true;
    }
    return false;
  }
  // 列表拿到了才能下结论；空数组只能等运行时失败再说
  function zhMissing() { return voices.length > 0 && !voiceHas(/^zh/i); }

  function pickVoice(lang) {
    var prefs = lang === 'en'
      ? [/^en[-_]US/i, /^en[-_]GB/i, /^en/i]
      : [/^zh[-_]CN/i, /^zh[-_]Hans/i, /^zh/i];
    for (var p = 0; p < prefs.length; p++) {
      for (var i = 0; i < voices.length; i++) {
        if (prefs[p].test(voices[i].lang || '')) return voices[i];
      }
    }
    return null;
  }

  /* ---------------------------------------------------------------- 播放 */

  var queue = [];      // 本次要念的 unit 下标
  var cursor = 0;      // 停在 queue 的第几个
  var speaking = false;
  var paused = false;
  var stopped = false;
  var keepAlive = null; // 当前 utterance 要留引用，否则 Chrome 会把还没念的 GC 掉
  var lit = null;       // 正在高亮的块
  var notice = '';      // 停下来的原因（读不成时留给读者看，别静默）
  var guard = null;     // 单段「出声/报错」看门狗
  var zhFail = 0;       // 中文段连续失败次数
  var silent = 0;       // 完全没出声（无 onstart 也无报错）的连续段数

  function light(el) {
    if (lit === el) return;
    if (lit) lit.classList.remove('reading');
    lit = el;
    if (!el) return;
    el.classList.add('reading');
    var r = el.getBoundingClientRect();
    // 只在「看不见这一块」时才滚，别打断正在看上文的人
    if (r.top < 70 || r.bottom > window.innerHeight - 24) {
      try {
        el.scrollIntoView({ block: 'center', behavior: 'smooth' });
      } catch (e) {
        el.scrollIntoView();
      }
    }
  }

  function label() {
    if (!speaking && !paused) {
      mainBtn.textContent = mainBtn.getAttribute('data-idle') || '朗读全文';
      status.textContent = notice;
      stopBtn.hidden = true;
      return;
    }
    mainBtn.textContent = paused ? '继续' : '暂停';
    stopBtn.hidden = false;
    status.textContent = queue.length
      ? '第 ' + Math.min(cursor + 1, queue.length) + ' / ' + queue.length + ' 段'
      : '';
  }

  function finish() {
    speaking = false;
    paused = false;
    cursor = 0;
    queue = [];
    keepAlive = null;
    clearTimeout(guard);
    light(null);
    label();
  }

  // 读不下去就停下来说清楚：静默跳段会让人以为「这篇本来就没写中文」
  function fail(msg) {
    stopped = true;
    synth.cancel();
    speaking = false;
    paused = false;
    queue = [];
    cursor = 0;
    keepAlive = null;
    clearTimeout(guard);
    light(null);
    notice = msg;
    label();
  }

  function say(i) {
    if (stopped) return;
    if (i >= queue.length) { finish(); return; }
    cursor = i;
    var u = units[queue[i]];
    var utt = new SpeechSynthesisUtterance(u.text);
    utt.lang = u.lang === 'en' ? 'en-US' : 'zh-CN';
    var v = pickVoice(u.lang);
    if (v) utt.voice = v;
    utt.rate = u.lang === 'en' ? 0.95 : 1;
    utt.pitch = 1;
    var started = false;
    utt.onstart = function () {
      started = true;
      clearTimeout(guard);
      silent = 0;                        // 真出声了，整体不可用的怀疑解除
      if (u.lang === 'zh') zhFail = 0;   // 能出声就算这颗音色可用
      paused = false;
      light(u.el);
      label();
    };
    utt.onend = function () {
      clearTimeout(guard);
      if (stopped) return;
      say(i + 1);
    };
    // 用户点暂停/停止会抛 interrupted，别当成错误去跳段
    utt.onerror = function (e) {
      clearTimeout(guard);
      var why = (e && e.error) || '';
      if (stopped || why === 'interrupted' || why === 'canceled') return;
      // 中文连挂 3 段就别再往下试了——后面每段都会以同样方式失败，
      // 表现成「静音跑完全篇、只有英文出声」，读者只会以为是内容没中文。
      if (u.lang === 'zh' && ++zhFail >= 3) { fail(ZH_SHORT); return; }
      say(i + 1);
    };
    // 安卓部分机型语言不支持时「不出声也不报错」，整条链会卡在第一段。
    // 8 秒连 onstart 都没有，按没读成处理；连着两段完全静默就不是「没有中文音色」
    // 而是这个浏览器根本发不出声（微信内核常见），直接说清楚别再往下耗。
    guard = setTimeout(function () {
      if (stopped || started || cursor !== i) return;
      if (++silent >= 2) { fail(SILENT_HINT); return; }
      if (u.lang === 'zh' && ++zhFail >= 3) { fail(ZH_SHORT); return; }
      say(i + 1);
    }, 8000);
    keepAlive = utt;
    synth.speak(utt);
    label();
  }

  function start(enOnly) {
    var old = synth.speaking || synth.pending;
    synth.cancel();
    stopped = false;
    paused = false;
    notice = '';
    zhFail = 0;
    queue = [];
    for (var i = 0; i < units.length; i++) {
      if (enOnly && units[i].lang !== 'en') continue;
      queue.push(i);
    }
    if (!queue.length) {
      status.textContent = '这一期没有可读的英文段落';
      return;
    }
    speaking = true;
    // cancel 之后立刻 speak，Safari 偶尔会吞第一条；给一帧缓冲
    if (old) { setTimeout(function () { say(0); }, 60); }
    else { say(0); }
  }

  function stop() {
    stopped = true;
    synth.cancel();
    finish();
  }

  /* ---------------------------------------------------------------- 交互 */

  mainBtn.setAttribute('data-idle', '朗读全文');
  enBtn.hidden = !hasEn;
  stopBtn.hidden = true;

  // 音色列表里一个中文都没有时，先在小字里提醒一句（安卓 Chrome 的
  // getVoices() 可能晚到，所以延迟再查一次）。不拦着用户点，只是别让人白等。
  function warnMissing() {
    if (!note || !zhMissing() || note.classList.contains('warn')) return;
    note.textContent = ZH_SHORT + ZH_STEPS;
    note.classList.add('warn');
  }
  warnMissing();
  setTimeout(warnMissing, 1500);

  mainBtn.addEventListener('click', function () {
    if (!speaking && !paused) { start(false); return; }
    if (paused) {
      synth.resume();
      paused = false;
      label();
      return;
    }
    synth.pause();
    paused = true;
    label();
  });

  enBtn.addEventListener('click', function () { start(true); });
  stopBtn.addEventListener('click', stop);

  // 离开页面时关掉，别让声音跟着跑到别的页面
  window.addEventListener('pagehide', function () { synth.cancel(); });
  window.addEventListener('beforeunload', function () { synth.cancel(); });
})();
