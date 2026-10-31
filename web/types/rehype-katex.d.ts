/**
 * `rehype-katex` publishes no type declarations, so importing it fails the
 * strict build with TS7016 and takes the whole `typecheck` and `test:node`
 * run with it. The package is consumed in one place — as a rehype plugin in
 * the markdown renderer — so it is declared here as the plugin it is rather
 * than as an untyped `any`, which would make the two call sites silently
 * accept anything.
 */
declare module "rehype-katex" {
  import type { Plugin } from "unified";

  const rehypeKatex: Plugin;
  export default rehypeKatex;
}
