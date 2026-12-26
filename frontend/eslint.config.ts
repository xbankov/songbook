import comments from '@eslint-community/eslint-plugin-eslint-comments/configs'
import prettier from 'eslint-config-prettier'
import playwright from 'eslint-plugin-playwright'
import pluginVue from 'eslint-plugin-vue'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import globals from 'globals'

export default defineConfigWithVueTs(
  {
    ignores: [
      'dist/',
      'android/',
      'playwright-report/',
      'test-results/',
      'public/',
      'e2e/fixtures/',
      // Not linted yet; each folder leaves this list once its findings are fixed.
      'e2e/',
      'src/components/',
      'src/composables/',
      'src/views/',
    ],
  },
  { linterOptions: { reportUnusedDisableDirectives: 'error' } },
  pluginVue.configs['flat/recommended'],
  vueTsConfigs.strictTypeChecked,
  vueTsConfigs.stylisticTypeChecked,
  {
    files: ['**/*.ts', '**/*.vue'],
    languageOptions: {
      parserOptions: {
        // The build and test configs are not part of tsconfig.json.
        projectService: { allowDefaultProject: ['*.config.ts'] },
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  comments.recommended,
  {
    rules: {
      eqeqeq: 'error',
      'no-console': ['error', { allow: ['warn', 'error'] }],
      'no-alert': 'error',
      'prefer-const': 'error',
      '@eslint-community/eslint-comments/require-description': 'error',
      '@eslint-community/eslint-comments/no-unused-disable': 'error',
      // `text || fallback` replaces an empty string on purpose; `??` would keep it.
      '@typescript-eslint/prefer-nullish-coalescing': [
        'error',
        { ignorePrimitives: { string: true } },
      ],
      // A number always prints as expected; the rule still catches objects and null.
      '@typescript-eslint/restrict-template-expressions': ['error', { allowNumber: true }],
    },
  },
  {
    files: ['src/**/*.vue'],
    rules: {
      'vue/block-lang': ['error', { script: { lang: 'ts' } }],
      'vue/component-api-style': ['error', ['script-setup']],
      'vue/block-order': ['error', { order: ['script', 'template', 'style'] }],
      'vue/define-macros-order': 'error',
      'vue/define-props-declaration': ['error', 'type-based'],
      'vue/define-emits-declaration': ['error', 'type-based'],
      'vue/require-explicit-emits': 'error',
      'vue/no-undef-components': ['error', { ignorePatterns: ['^[Rr]outer-?([Ll]ink|[Vv]iew)$'] }],
      'vue/no-unused-refs': 'error',
      'vue/no-unused-properties': 'error',
      'vue/no-useless-v-bind': 'error',
      'vue/no-v-html': 'error',
      'vue/prefer-true-attribute-shorthand': 'error',
      'vue/no-static-inline-styles': 'error',
      'vue/no-required-prop-with-default': 'error',
      'vue/require-typed-ref': 'error',
      'vue/component-name-in-template-casing': ['error', 'PascalCase'],
    },
  },
  {
    files: ['src/**/*.test.ts'],
    rules: {
      // Test doubles must match async functions and callbacks even when they do nothing.
      '@typescript-eslint/require-await': 'off',
      '@typescript-eslint/no-empty-function': 'off',
      // Vitest mocks such as `expect(api.get)` are read, never called unbound.
      '@typescript-eslint/unbound-method': 'off',
    },
  },
  { files: ['e2e/**/*.ts'], ...playwright.configs['flat/recommended'] },
  { files: ['scripts/**/*.mjs', '*.config.ts'], languageOptions: { globals: globals.node } },
  prettier,
  // Set after Prettier's config, which turns it off. A one-line `if (x) return`
  // is clear without braces; a body on its own line must have them.
  { rules: { curly: ['error', 'multi-line'] } },
)
