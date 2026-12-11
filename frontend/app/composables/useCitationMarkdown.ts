import MarkdownIt from 'markdown-it'
import { useId } from 'vue'
import type { Citation } from '~/composables/useChatStream'

/**
 * Render an answer as markdown and turn the [n] markers the model writes into
 * links to the matching source entry. Both chat and the playground use this,
 * so their citation behavior stays the same.
 */
export function useCitationMarkdown(
  content: () => string,
  citations: () => Citation[] | undefined,
) {
  const anchorPrefix = useId()

  function citationNumber(citation: Citation, index: number) {
    return citation.number ?? index + 1
  }

  function citationAnchor(number: number) {
    return `${anchorPrefix}-citation-${number}`
  }

  const citedNumbers = computed(() => {
    const numbers = new Set<number>()
    ;(citations() || []).forEach((citation, index) =>
      numbers.add(citationNumber(citation, index)),
    )
    return numbers
  })

  const md = new MarkdownIt({ html: false, linkify: true, breaks: true })
  const renderLink =
    md.renderer.rules.link_open ??
    ((tokens, idx, options, _env, self) => self.renderToken(tokens, idx, options))

  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    const href = tokens[idx]?.attrGet('href') ?? ''
    // Content from documents and the web is untrusted: only allow http(s) links.
    if (!/^https?:\/\//i.test(href)) tokens[idx]?.attrSet('href', '#')
    tokens[idx]?.attrSet('target', '_blank')
    tokens[idx]?.attrSet('rel', 'noopener noreferrer nofollow')
    return renderLink(tokens, idx, options, env, self)
  }

  md.inline.ruler.before('link', 'citation_ref', (state, silent) => {
    if (state.src.charCodeAt(state.pos) !== 0x5b) return false
    const match = /^\[(\d{1,3})\]/.exec(state.src.slice(state.pos, state.pos + 6))
    if (!match) return false
    const number = Number(match[1])
    if (!citedNumbers.value.has(number)) return false
    if (!silent) {
      const token = state.push('html_inline', '', 0)
      token.content =
        `<a class="citation-ref" href="#${citationAnchor(number)}"` +
        ` title="Go to source ${number}">[${number}]</a>`
    }
    state.pos += match[0].length
    return true
  })

  const rendered = computed(() => md.render(content() || ''))

  return { rendered, citationNumber, citationAnchor }
}
