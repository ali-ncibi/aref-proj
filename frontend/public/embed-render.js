/* Standalone markdown and citation renderer for the Aref embed widget. */
(function () {
  'use strict'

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

  window.ArefEmbedRender = { renderMarkdown: renderMarkdown }
})()
