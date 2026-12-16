/* Aref embeddable chat widget.
 * Add one script tag: <script src="https://aref.example/embed.js" data-key="aref_pk_..." defer></script>
 * Optional data attributes: data-api, data-title, data-accent, data-position="left".
 */
(function () {
  'use strict'

  var script = document.currentScript
  if (!script) return
  var key = (script.getAttribute('data-key') || script.getAttribute('data-api-key') || '').trim()
  if (!key) {
    console.warn('[Aref] Add data-key to the embed script tag.')
    return
  }

  var scriptUrl = new URL(script.src, window.location.href)
  var apiBase = (script.getAttribute('data-api') || scriptUrl.origin).replace(/\/+$/, '')
  var titleOverride = (script.getAttribute('data-title') || '').trim()
  var accent = (script.getAttribute('data-accent') || '').trim() || '#4f46e5'
  var side = script.getAttribute('data-position') === 'left' ? 'left' : 'right'
  // Set from the stable key id after /agent returns, so a rotated key keeps
  // the same conversation storage.
  var storageKey = ''
  var syncKey = ''
  var legacyStorageKey = ''

  function readConversation() {
    try {
      var stored = window.localStorage.getItem(storageKey)
      if (stored) return stored
      if (legacyStorageKey) {
        var legacy = window.localStorage.getItem(legacyStorageKey)
        if (legacy) {
          window.localStorage.setItem(storageKey, legacy)
          window.localStorage.removeItem(legacyStorageKey)
          return legacy
        }
      }
      return null
    } catch (error) {
      return null
    }
  }

  function saveConversation(id) {
    try {
      if (id) window.localStorage.setItem(storageKey, id)
      else window.localStorage.removeItem(storageKey)
    } catch (error) {
      // Storage can be blocked in private modes. The chat still works in this page.
    }
  }

  function escapeHtml(value) {
    return String(value || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
  }

  function safeHref(raw) {
    var url = String(raw || '').trim()
    if (!/^https?:\/\//i.test(url)) return null
    return url
  }

  function renderInline(raw, cited) {
    var stash = []
    function keep(html) {
      stash.push(html)
      return '\u0000' + (stash.length - 1) + '\u0000'
    }

    var text = String(raw || '')

    // Code spans stay literal.
    text = text.replace(/`([^`\n]+)`/g, function (_match, code) {
      return keep('<code>' + escapeHtml(code) + '</code>')
    })

    // Markdown links: only http and https are allowed.
    text = text.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, function (_match, label, url) {
      var href = safeHref(url)
      if (!href) return label
      return keep(
        '<a href="' +
          escapeHtml(href) +
          '" target="_blank" rel="noopener noreferrer nofollow">' +
          escapeHtml(label) +
          '</a>',
      )
    })

    // Escape the rest before adding any markup.
    text = escapeHtml(text)

    // Citation markers [n] become buttons when the source exists.
    text = text.replace(/\[(\d{1,4})\](?!\()/g, function (match, number) {
      if (!cited[number]) return match
      return keep(
        '<button type="button" class="cite-ref" data-cite="' +
          number +
          '" title="Show source ' +
          number +
          '">[' +
          number +
          ']</button>',
      )
    })

    text = text.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    text = text.replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
    text = text.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')

    // Bare http(s) links in the escaped text.
    text = text.replace(/\bhttps?:\/\/[^\s<>]+/g, function (url) {
      var trail = ''
      while (/[.,;:!?)\]]$/.test(url)) {
        trail = url.slice(-1) + trail
        url = url.slice(0, -1)
      }
      if (!url) return trail
      return (
        keep(
          '<a href="' +
            url +
            '" target="_blank" rel="noopener noreferrer nofollow">' +
            url +
            '</a>',
        ) + trail
      )
    })

    return text.replace(/\u0000(\d+)\u0000/g, function (_match, index) {
      return stash[Number(index)] || ''
    })
  }

  function renderMarkdown(source, citations) {
    var cited = {}
    ;(citations || []).forEach(function (item, index) {
      cited[item.number || index + 1] = true
    })
    var lines = String(source || '')
      .replace(/\r\n?/g, '\n')
      .split('\n')
    var out = []
    var i = 0

    function inline(value) {
      return renderInline(value, cited).replace(/\n/g, '<br>')
    }

    while (i < lines.length) {
      var line = lines[i]

      if (/^\s*```/.test(line)) {
        var code = []
        i++
        while (i < lines.length && !/^\s*```/.test(lines[i])) {
          code.push(lines[i])
          i++
        }
        if (i < lines.length) i++
        out.push('<pre><code>' + escapeHtml(code.join('\n')) + '</code></pre>')
        continue
      }

      if (!line.trim()) {
        i++
        continue
      }

      var heading = /^\s*(#{1,4})\s+(.*)$/.exec(line)
      if (heading) {
        var level = heading[1].length <= 2 ? 3 : 4
        out.push(
          '<h' + level + '>' + inline(heading[2].trim()) + '</h' + level + '>',
        )
        i++
        continue
      }

      if (/^\s*([-*•]|\d+[.)])\s+/.test(line)) {
        var ordered = /^\s*\d+[.)]\s+/.test(line)
        var tag = ordered ? 'ol' : 'ul'
        var items = []
        while (i < lines.length && /^\s*([-*•]|\d+[.)])\s+/.test(lines[i])) {
          var item = lines[i].replace(/^\s*([-*•]|\d+[.)])\s+/, '')
          i++
          while (
            i < lines.length &&
            lines[i].trim() &&
            !/^\s*([-*•]|\d+[.)])\s+/.test(lines[i]) &&
            !/^\s*(```|#{1,4}\s|>\s?)/.test(lines[i])
          ) {
            item += '\n' + lines[i].trim()
            i++
          }
          items.push('<li>' + inline(item) + '</li>')
        }
        out.push('<' + tag + '>' + items.join('') + '</' + tag + '>')
        continue
      }

      if (/^\s*>\s?/.test(line)) {
        var quote = []
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          quote.push(lines[i].replace(/^\s*>\s?/, ''))
          i++
        }
        out.push('<blockquote>' + inline(quote.join('\n')) + '</blockquote>')
        continue
      }

      var paragraph = []
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^\s*(```|#{1,4}\s|>\s?|([-*•]|\d+[.)])\s+)/.test(lines[i])
      ) {
        paragraph.push(lines[i])
        i++
      }
      out.push('<p>' + inline(paragraph.join('\n')) + '</p>')
    }

    return out.join('')
  }

  var ICON_UP =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>'
  var ICON_DOWN =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>'

  function boot() {
    if (!document.body) {
      document.addEventListener('DOMContentLoaded', boot, { once: true })
      return
    }

    var headers = { Authorization: 'Bearer ' + key }
    fetch(apiBase + '/api/public/v1/agent', {
      method: 'GET',
      mode: 'cors',
      credentials: 'omit',
      headers: headers,
    })
      .then(function (response) {
        if (!response.ok) throw new Error('agent unavailable')
        return response.json()
      })
      .then(function (agent) {
        mount(agent || {})
      })
      .catch(function () {
        console.warn('[Aref] The widget is not available for this key or site.')
      })
  }

  function mount(agent) {
    var identity = agent.key_id || key
    storageKey = 'aref_embed_conversation:' + identity
    syncKey = 'aref_embed_sync:' + identity
    var secretStorageKey = 'aref_embed_conversation:' + key
    legacyStorageKey = secretStorageKey === storageKey ? '' : secretStorageKey

    var host = document.createElement('div')
    host.setAttribute('data-aref-widget', key.slice(0, 12))
    host.style.position = 'fixed'
    host.style.zIndex = '2147483000'
    host.style.bottom = '0'
    host.style[side] = '0'
    host.style.setProperty('--aref-accent', accent)
    var shadow = host.attachShadow({ mode: 'open' })
    shadow.innerHTML = [
      '<style>',
      ':host{--bg:#fff;--fg:#18181b;--muted:#71717a;--line:#e4e4e7;--soft:#f4f4f5;--user:#18181b;--user-fg:#fff;--err:#b91c1c;font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}',
      '@media (prefers-color-scheme: dark){:host{--bg:#18181b;--fg:#fafafa;--muted:#a1a1aa;--line:#3f3f46;--soft:#27272a;--user:#fafafa;--user-fg:#18181b;--err:#fca5a5}}',
      '*{box-sizing:border-box}',
      '.launcher{position:fixed;bottom:20px;width:56px;height:56px;border:0;border-radius:50%;background:var(--aref-accent,#4f46e5);color:#fff;box-shadow:0 8px 28px rgba(0,0,0,.22);cursor:pointer;display:flex;align-items:center;justify-content:center;z-index:2147483000}',
      '.launcher:hover{filter:brightness(1.06)}',
      '.launcher:focus-visible,.close:focus-visible,.send:focus-visible,.newchat:focus-visible{outline:2px solid var(--aref-accent,#4f46e5);outline-offset:2px}',
      '.launcher svg{width:26px;height:26px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}',
      '.right .launcher{right:20px}.left .launcher{left:20px}',
      '.panel{position:fixed;bottom:88px;width:min(390px,calc(100vw - 32px));height:min(580px,calc(100vh - 116px));background:var(--bg);color:var(--fg);border:1px solid var(--line);border-radius:16px;box-shadow:0 18px 55px rgba(0,0,0,.24);display:flex;flex-direction:column;overflow:hidden;z-index:2147483000}',
      '.right .panel{right:20px}.left .panel{left:20px}',
      '.panel[hidden]{display:none}',
      '.head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 16px;background:var(--aref-accent,#4f46e5);color:#fff}',
      '.title{font-size:15px;font-weight:650;line-height:1.25;overflow-wrap:anywhere}',
      '.sub{font-size:11px;opacity:.82;margin-top:2px}',
      '.head-actions{display:flex;align-items:center;gap:4px;flex:none}',
      '.newchat{border:0;background:transparent;color:#fff;height:30px;border-radius:8px;font:inherit;font-size:12px;font-weight:600;padding:0 9px;cursor:pointer}',
      '.newchat:hover{background:rgba(255,255,255,.16)}',
      '.close{border:0;background:transparent;color:#fff;width:30px;height:30px;border-radius:8px;font-size:22px;line-height:1;cursor:pointer;flex:none}',
      '.close:hover{background:rgba(255,255,255,.16)}',
      '.messages{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:10px;background:var(--bg)}',
      '.row{display:flex;flex-direction:column;max-width:88%}',
      '.row.user{align-self:flex-end;align-items:flex-end}',
      '.row.assistant{align-self:flex-start;align-items:flex-start}',
      '.bubble{padding:9px 12px;border-radius:13px;font-size:14px;line-height:1.45;white-space:pre-wrap;overflow-wrap:anywhere}',
      '.row.user .bubble{background:var(--user);color:var(--user-fg);border-bottom-right-radius:4px}',
      '.row.assistant .bubble{background:var(--soft);color:var(--fg);border-bottom-left-radius:4px}',
      '.row.assistant .bubble.md{white-space:normal}',
      '.row.assistant .bubble.error{background:transparent;color:var(--err);padding-left:0}',
      '.md p{margin:0 0 8px}.md p:last-child{margin-bottom:0}',
      '.md h3,.md h4{margin:10px 0 5px;font-size:14px;font-weight:650}.md h4{font-size:13px}',
      '.md ul,.md ol{margin:4px 0 8px;padding-left:18px}.md li{margin:2px 0}',
      '.md code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;background:rgba(127,127,127,.16);padding:1px 4px;border-radius:4px}',
      '.md pre{background:rgba(127,127,127,.14);padding:9px 10px;border-radius:9px;overflow-x:auto;margin:6px 0}',
      '.md pre code{background:transparent;padding:0;white-space:pre}',
      '.md a{color:var(--aref-accent,#4f46e5);text-decoration:underline;overflow-wrap:anywhere}',
      '.md blockquote{margin:6px 0;padding-left:9px;border-left:3px solid var(--line);color:var(--muted)}',
      '.cite-ref{display:inline;border:0;background:transparent;color:var(--aref-accent,#4f46e5);font:inherit;font-weight:600;padding:0 1px;cursor:pointer;text-decoration:underline}',
      '.cite-ref:focus-visible,.source:focus-visible,.act:focus-visible{outline:2px solid var(--aref-accent,#4f46e5);outline-offset:2px}',
      '.sources{display:flex;flex-wrap:wrap;gap:5px;margin-top:5px}',
      '.source{font:inherit;font-size:11px;color:var(--muted);background:transparent;border:1px solid var(--line);border-radius:999px;padding:2px 8px;max-width:100%;overflow-wrap:anywhere;cursor:pointer;text-align:left}',
      '.source:hover{border-color:var(--aref-accent,#4f46e5);color:var(--fg)}',
      '.actions{display:flex;gap:4px;margin-top:4px;align-items:center}',
      '.act{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border:1px solid transparent;border-radius:7px;background:transparent;color:var(--muted);cursor:pointer;padding:0}',
      '.act:hover{border-color:var(--line);color:var(--fg)}',
      '.act[aria-pressed="true"]{color:var(--aref-accent,#4f46e5);border-color:var(--aref-accent,#4f46e5);background:rgba(127,127,127,.08)}',
      '.act svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}',
      '.note{font-size:11px;color:var(--muted)}',
      '.source-view{position:absolute;inset:0;background:var(--bg);display:flex;flex-direction:column;z-index:5}',
      '.source-view[hidden]{display:none}',
      '.source-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 16px;border-bottom:1px solid var(--line)}',
      '.source-title{font-size:14px;font-weight:650;overflow-wrap:anywhere}',
      '.source-meta{font-size:11px;color:var(--muted);margin-top:2px}',
      '.source-close{border:0;background:transparent;color:var(--fg);width:30px;height:30px;border-radius:8px;font-size:22px;line-height:1;cursor:pointer;flex:none}',
      '.source-close:hover{background:var(--soft)}',
      '.source-close:focus-visible{outline:2px solid var(--aref-accent,#4f46e5);outline-offset:2px}',
      '.source-body{flex:1;overflow-y:auto;padding:14px 16px;font-size:13px;line-height:1.55;white-space:pre-wrap;overflow-wrap:anywhere}',
      '.form{display:flex;align-items:flex-end;gap:8px;padding:10px 12px;border-top:1px solid var(--line);background:var(--bg)}',
      'textarea{flex:1;resize:none;min-height:40px;max-height:120px;border:1px solid var(--line);border-radius:11px;background:transparent;color:var(--fg);padding:9px 11px;font:inherit;font-size:14px;line-height:1.4;outline:none}',
      'textarea:focus{border-color:var(--aref-accent,#4f46e5);box-shadow:0 0 0 2px color-mix(in srgb,var(--aref-accent,#4f46e5) 22%,transparent)}',
      '.send{border:0;border-radius:11px;background:var(--aref-accent,#4f46e5);color:#fff;font:inherit;font-size:13px;font-weight:600;padding:0 14px;height:40px;cursor:pointer;flex:none}',
      '.send:disabled{opacity:.45;cursor:default}',
      '</style>',
      '<div class="' + side + '">',
      '<button class="launcher" type="button" aria-label="Open chat" aria-expanded="false">',
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H7l-4 2 1.2-4.2A8 8 0 1 1 21 12Z"/><path d="M8.5 11.5h.01M12 11.5h.01M15.5 11.5h.01"/></svg>',
      '</button>',
      '<section class="panel" hidden aria-label="Chat">',
      '<header class="head"><div><div class="title"></div><div class="sub">Ask about our documents</div></div><div class="head-actions"><button class="newchat" type="button" aria-label="Start a new chat">New chat</button><button class="close" type="button" aria-label="Close chat">&times;</button></div></header>',
      '<div class="source-view" hidden role="dialog" aria-label="Source">',
      '<div class="source-head"><div><div class="source-title"></div><div class="source-meta"></div></div><button class="source-close" type="button" aria-label="Close source">&times;</button></div>',
      '<div class="source-body"></div>',
      '</div>',
      '<div class="messages" role="log" aria-live="polite"></div>',
      '<form class="form"><textarea rows="1" maxlength="20000" placeholder="Write a message…" aria-label="Message"></textarea><button class="send" type="submit">Send</button></form>',
      '</section>',
      '</div>',
    ].join('')

    var launcher = shadow.querySelector('.launcher')
    var panel = shadow.querySelector('.panel')
    var closeButton = shadow.querySelector('.close')
    var newChatButton = shadow.querySelector('.newchat')
    var list = shadow.querySelector('.messages')
    var form = shadow.querySelector('form')
    var input = shadow.querySelector('textarea')
    var sendButton = shadow.querySelector('.send')
    var titleEl = shadow.querySelector('.title')
    var sourceView = shadow.querySelector('.source-view')
    var sourceTitle = shadow.querySelector('.source-title')
    var sourceMeta = shadow.querySelector('.source-meta')
    var sourceBody = shadow.querySelector('.source-body')
    var sourceClose = shadow.querySelector('.source-close')
    titleEl.textContent = titleOverride || agent.name || 'Chat'
    var welcome = (agent.description || '').trim() || 'How can I help you today?'

    var conversationId = readConversation()
    var busy = false
    var pendingSync = false
    // Set when another tab clears or replaces the conversation during a stream.
    var superseded = false

    document.body.appendChild(host)

    function scrollToEnd() {
      list.scrollTop = list.scrollHeight
    }

    function paintAssistant(entry) {
      if (entry.error) {
        entry.bubble.textContent = entry.text
        return
      }
      if (!entry.text) {
        entry.bubble.textContent = '…'
        return
      }
      entry.bubble.innerHTML = renderMarkdown(entry.text, entry.citations)
    }

    function showError(entry, message) {
      entry.error = true
      entry.bubble.classList.add('error')
      entry.text = message
      paintAssistant(entry)
    }

    function addRow(role, text) {
      var row = document.createElement('div')
      row.className = 'row ' + role
      var bubble = document.createElement('div')
      bubble.className = role === 'assistant' ? 'bubble md' : 'bubble'
      if (role === 'user') bubble.textContent = text || ''
      row.appendChild(bubble)
      list.appendChild(row)
      var entry = {
        row: row,
        bubble: bubble,
        role: role,
        text: text || '',
        citations: [],
        messageId: null,
        conversationId: null,
        feedback: '',
        sources: null,
        actions: null,
        savingFeedback: false,
        error: false,
      }
      if (role === 'assistant') {
        paintAssistant(entry)
        bubble.addEventListener('click', function (event) {
          var target = event.target
          var button = target && target.closest ? target.closest('.cite-ref') : null
          if (!button) return
          openSource(entry, Number(button.getAttribute('data-cite')))
        })
      }
      scrollToEnd()
      return entry
    }

    function citationAt(entry, number) {
      for (var i = 0; i < entry.citations.length; i++) {
        var item = entry.citations[i]
        if ((item.number || i + 1) === number) return item
      }
      return null
    }

    function openSource(entry, number) {
      var item = citationAt(entry, number)
      if (!item) return
      sourceTitle.textContent = '[' + number + '] ' + (item.title || 'Source')
      sourceMeta.textContent = item.page ? 'Page ' + item.page : 'Source text'
      sourceBody.textContent = String(item.snippet || '').trim() || 'No source text is available.'
      sourceView.hidden = false
      sourceClose.focus()
    }

    function closeSource() {
      sourceView.hidden = true
    }

    function renderSources(entry) {
      if (entry.sources) {
        entry.sources.remove()
        entry.sources = null
      }
      if (!entry.citations.length) return
      var wrap = document.createElement('div')
      wrap.className = 'sources'
      entry.citations.forEach(function (item, index) {
        var number = item.number || index + 1
        var chip = document.createElement('button')
        chip.type = 'button'
        chip.className = 'source'
        var label = '[' + number + '] ' + (item.title || 'Source')
        if (item.page) label += ' · p.' + item.page
        chip.textContent = label
        chip.title = item.snippet || 'Show source text'
        chip.addEventListener('click', function () {
          openSource(entry, number)
        })
        wrap.appendChild(chip)
      })
      entry.row.insertBefore(wrap, entry.actions || null)
      entry.sources = wrap
      scrollToEnd()
    }

    function saveFeedback(entry, value) {
      var convId = entry.conversationId || conversationId
      return fetch(
        apiBase +
          '/api/public/v1/conversations/' +
          convId +
          '/messages/' +
          entry.messageId +
          '/feedback',
        {
          method: 'PATCH',
          mode: 'cors',
          credentials: 'omit',
          headers: {
            Authorization: 'Bearer ' + key,
            'Content-Type': 'application/json',
          },
          body: JSON.stringify({ feedback: value }),
        },
      ).then(function (response) {
        if (!response.ok) throw new Error('feedback failed')
        return response.json()
      })
    }

    function addActions(entry) {
      if (entry.role !== 'assistant' || !entry.messageId || entry.actions) return
      var wrap = document.createElement('div')
      wrap.className = 'actions'
      wrap.innerHTML =
        '<button type="button" class="act up" aria-label="Good answer" aria-pressed="false" title="Good answer">' +
        ICON_UP +
        '</button>' +
        '<button type="button" class="act down" aria-label="Bad answer" aria-pressed="false" title="Bad answer">' +
        ICON_DOWN +
        '</button>' +
        '<span class="note" aria-live="polite"></span>'
      var up = wrap.querySelector('.up')
      var down = wrap.querySelector('.down')
      var note = wrap.querySelector('.note')

      function refresh() {
        up.setAttribute('aria-pressed', entry.feedback === 'up' ? 'true' : 'false')
        down.setAttribute('aria-pressed', entry.feedback === 'down' ? 'true' : 'false')
      }

      function rate(value) {
        if (entry.savingFeedback) return
        var next = entry.feedback === value ? 'none' : value
        entry.savingFeedback = true
        saveFeedback(entry, next)
          .then(function (saved) {
            entry.feedback = saved.feedback || ''
            note.textContent = entry.feedback ? 'Thanks for the feedback.' : ''
            refresh()
            broadcastSync()
          })
          .catch(function () {
            note.textContent = 'Could not save feedback.'
          })
          .then(function () {
            entry.savingFeedback = false
          })
      }

      up.addEventListener('click', function () {
        rate('up')
      })
      down.addEventListener('click', function () {
        rate('down')
      })
      refresh()
      entry.row.appendChild(wrap)
      entry.actions = wrap
      scrollToEnd()
    }

    function broadcastSync() {
      try {
        window.localStorage.setItem(
          syncKey,
          String(Date.now()) + ':' + Math.random(),
        )
      } catch (error) {
        // Storage can be blocked in private modes. This tab still works.
      }
    }

    function applyConversation(messages) {
      list.innerHTML = ''
      addRow('assistant', welcome)
      ;(messages || []).forEach(function (item) {
        if (item.role === 'user') {
          addRow('user', item.content || '')
          return
        }
        var entry = addRow('assistant', item.content || '')
        entry.messageId = item.id || null
        entry.conversationId = conversationId
        entry.citations = item.citations || []
        entry.feedback = item.feedback || ''
        renderSources(entry)
        paintAssistant(entry)
        addActions(entry)
      })
    }

    // allowBusy is for the first load, which runs while the input is disabled.
    function loadConversation(allowBusy) {
      if (!conversationId) {
        applyConversation([])
        return Promise.resolve()
      }
      var requestedId = conversationId
      return fetch(apiBase + '/api/public/v1/conversations/' + requestedId, {
        method: 'GET',
        mode: 'cors',
        credentials: 'omit',
        headers: { Authorization: 'Bearer ' + key },
      })
        .then(function (response) {
          if (response.status === 404) {
            if (conversationId === requestedId) {
              conversationId = null
              saveConversation(null)
            }
            return { messages: [] }
          }
          if (!response.ok) throw new Error('conversation history unavailable')
          return response.json()
        })
        .then(function (data) {
          if (conversationId !== requestedId) return
          if (busy && !allowBusy) {
            pendingSync = true
            return
          }
          applyConversation((data && data.messages) || [])
        })
    }

    function syncConversation() {
      if (busy) {
        pendingSync = true
        return
      }
      conversationId = readConversation()
      loadConversation(false).catch(function () {})
    }

    function setBusy(value) {
      busy = value
      sendButton.disabled = value
      input.disabled = value
      input.setAttribute('aria-busy', value ? 'true' : 'false')
    }

    function finishSend() {
      setBusy(false)
      var syncNow = pendingSync
      pendingSync = false
      superseded = false
      if (syncNow) syncConversation()
    }

    function openPanel() {
      panel.hidden = false
      launcher.setAttribute('aria-expanded', 'true')
      launcher.setAttribute('aria-label', 'Close chat')
      input.focus()
      scrollToEnd()
    }

    function closePanel() {
      panel.hidden = true
      launcher.setAttribute('aria-expanded', 'false')
      launcher.setAttribute('aria-label', 'Open chat')
      launcher.focus()
    }

    function startNewChat() {
      if (busy) return
      conversationId = null
      saveConversation(null)
      sourceView.hidden = true
      applyConversation([])
      input.focus()
      broadcastSync()
    }

    launcher.addEventListener('click', function () {
      if (panel.hidden) openPanel()
      else closePanel()
    })
    closeButton.addEventListener('click', closePanel)
    newChatButton.addEventListener('click', startNewChat)
    sourceClose.addEventListener('click', function () {
      closeSource()
      input.focus()
    })
    panel.addEventListener('keydown', function (event) {
      if (event.key !== 'Escape') return
      if (!sourceView.hidden) closeSource()
      else closePanel()
    })

    input.addEventListener('input', function () {
      input.style.height = 'auto'
      input.style.height = Math.min(input.scrollHeight, 120) + 'px'
    })
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault()
        form.requestSubmit ? form.requestSubmit() : send()
      }
    })
    form.addEventListener('submit', function (event) {
      event.preventDefault()
      send()
    })

    function parseError(response) {
      return response
        .json()
        .catch(function () {
          return null
        })
        .then(function (body) {
          var detail = body && body.detail
          var message = detail && typeof detail === 'object' ? detail.message : detail
          var code = detail && typeof detail === 'object' ? detail.code : ''
          return {
            code: code || 'request_failed',
            message: message || 'The assistant is not available right now. Try again later.',
          }
        })
    }

    function parseFrame(raw) {
      var event = 'message'
      var data = []
      raw.split('\n').forEach(function (line) {
        if (line.indexOf('event:') === 0) event = line.slice(6).trim()
        else if (line.indexOf('data:') === 0) data.push(line.slice(5).trim())
      })
      if (!data.length) return null
      return { event: event, data: data.join('\n') }
    }

    async function consume(response, entry) {
      var reader = response.body.getReader()
      var decoder = new TextDecoder()
      var buffer = ''
      var answer = ''
      var gotToken = false
      var failed = false

      function handle(frame) {
        if (!frame) return
        var payload
        try {
          payload = JSON.parse(frame.data)
        } catch (error) {
          return
        }
        if (frame.event === 'start') {
          if (payload.conversation_id) {
            var isNew = conversationId !== payload.conversation_id
            conversationId = payload.conversation_id
            entry.conversationId = conversationId
            if (!superseded) {
              saveConversation(conversationId)
              if (isNew) broadcastSync()
            }
          }
        } else if (frame.event === 'token') {
          if (!gotToken) {
            gotToken = true
            entry.text = ''
          }
          answer += payload.text || ''
          entry.text = answer
          paintAssistant(entry)
          scrollToEnd()
        } else if (frame.event === 'citations') {
          entry.citations = payload.items || []
          renderSources(entry)
          paintAssistant(entry)
        } else if (frame.event === 'error') {
          failed = true
          var message = payload.message || 'The assistant could not answer. Try again later.'
          if (answer) {
            entry.text = answer + '\n\n' + message
            paintAssistant(entry)
          } else {
            showError(entry, message)
          }
          scrollToEnd()
        } else if (frame.event === 'done') {
          if (payload.conversation_id) {
            conversationId = payload.conversation_id
            entry.conversationId = conversationId
            if (!superseded) saveConversation(conversationId)
          }
          if (payload.message_id) entry.messageId = payload.message_id
          addActions(entry)
          if (!superseded) broadcastSync()
        }
      }

      while (true) {
        var chunk = await reader.read()
        if (chunk.done) break
        buffer += decoder.decode(chunk.value, { stream: true })
        var parts = buffer.split('\n\n')
        buffer = parts.pop() || ''
        parts.forEach(function (part) {
          handle(parseFrame(part))
        })
      }
      if (buffer.trim()) handle(parseFrame(buffer))
      if (!gotToken && !failed) {
        showError(entry, 'No answer was returned. Try again.')
      }
    }

    async function send(attempt) {
      if (busy) return
      var text = input.value.trim()
      if (!text) return
      input.value = ''
      input.style.height = 'auto'
      setBusy(true)
      superseded = false
      var retry = attempt || 0

      for (;;) {
        var userRow = addRow('user', text)
        var assistant = addRow('assistant', '')
        var response
        try {
          response = await fetch(apiBase + '/api/public/v1/chat', {
            method: 'POST',
            mode: 'cors',
            credentials: 'omit',
            headers: {
              Authorization: 'Bearer ' + key,
              'Content-Type': 'application/json',
              Accept: 'text/event-stream',
            },
            body: JSON.stringify({
              message: text,
              conversation_id: conversationId || null,
              stream: true,
            }),
          })
        } catch (error) {
          showError(
            assistant,
            'The chat could not connect. Check your connection and try again.',
          )
          finishSend()
          return
        }

        if (!response.ok) {
          var info = await parseError(response)
          if (response.status === 409 && info.code === 'stale_conversation' && retry === 0) {
            userRow.row.remove()
            assistant.row.remove()
            conversationId = null
            saveConversation(null)
            retry = 1
            continue
          }
          showError(assistant, info.message)
          finishSend()
          return
        }
        if (!response.body) {
          showError(assistant, 'This browser cannot read streamed answers.')
          finishSend()
          return
        }

        try {
          await consume(response, assistant)
        } catch (error) {
          if (!assistant.text) {
            showError(assistant, 'The connection dropped. Try again.')
          }
        }
        finishSend()
        return
      }
    }

    window.addEventListener('storage', function (event) {
      if (event.key === storageKey && busy && event.newValue !== conversationId) {
        superseded = true
      }
      if (event.key === storageKey || event.key === syncKey) syncConversation()
    })

    applyConversation([])
    if (conversationId) {
      setBusy(true)
      loadConversation(true)
        .catch(function () {})
        .then(finishSend)
    }
  }

  boot()
})()
