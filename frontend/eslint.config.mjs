import prettier from 'eslint-config-prettier'
import perfectionist from 'eslint-plugin-perfectionist'

import withNuxt from './.nuxt/eslint.config.mjs'

export default withNuxt(prettier, {
  plugins: {
    perfectionist,
  },
  rules: {
    // Auto-sort and organize imports (also enforces imports at top)
    'perfectionist/sort-imports': [
      'error',
      {
        groups: ['type', ['builtin', 'external'], 'internal', ['parent', 'sibling', 'index']],
      },
    ],

    // One blank line between Vue template blocks (parent/child tags)
    'vue/padding-line-between-blocks': 'error',

    // Pre-existing patterns in this codebase — not lint errors to fix now
    'vue/no-multiple-template-root': 'off',
    'vue/no-v-html': 'off',
    '@typescript-eslint/no-unused-vars': 'off',
    'no-useless-escape': 'off',
  },
})
