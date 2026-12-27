import { marked, type MarkedExtension } from 'marked';
import katex from 'katex';

function renderLatex(tex: string, displayMode: boolean): string {
  try {
    return katex.renderToString(tex, { displayMode, throwOnError: false });
  } catch {
    return `<code>${tex}</code>`;
  }
}

const latexExtension: MarkedExtension = {
  extensions: [
    {
      name: 'latexBlock',
      level: 'block',
      start(src: string) { return src.indexOf('$$'); },
      tokenizer(src: string) {
        const match = src.match(/^\$\$([\s\S]+?)\$\$/);
        if (match) {
          return { type: 'latexBlock', raw: match[0], tex: match[1].trim() };
        }
      },
      renderer(token: any) {
        return renderLatex(token.tex, true);
      }
    },
    {
      name: 'latexInline',
      level: 'inline',
      start(src: string) { return src.indexOf('$'); },
      tokenizer(src: string) {
        const match = src.match(/^\$([^\$\n]+?)\$/);
        if (match) {
          return { type: 'latexInline', raw: match[0], tex: match[1].trim() };
        }
      },
      renderer(token: any) {
        return renderLatex(token.tex, false);
      }
    }
  ]
};

const copyButtonExtension: MarkedExtension = {
  renderer: {
    code({ text, lang }: { text: string; lang?: string }) {
      const encoded = encodeURIComponent(text);
      const escaped = text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
      const langClass = lang ? ` class="language-${lang}"` : '';
      return `<div class="code-block"><button class="copy-btn" data-copy="${encoded}">Copy</button><pre><code${langClass}>${escaped}</code></pre></div>`;
    }
  }
};

marked.use(latexExtension);
marked.use(copyButtonExtension);

export function renderMarkdown(src: string): string {
  return marked(src, { breaks: true }) as string;
}
