import MarkdownIt from 'markdown-it'

/** Build one safe markdown renderer for untrusted document and model text. */
export function createMarkdownRenderer(): MarkdownIt {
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
  return md
}

export function renderMarkdown(content: string | null | undefined, md = createMarkdownRenderer()): string {
  return md.render(content || '')
}

export function useMarkdown(content: () => string | null | undefined) {
  const md = createMarkdownRenderer()
  const rendered = computed(() => md.render(content() || ''))
  return { md, rendered }
}
