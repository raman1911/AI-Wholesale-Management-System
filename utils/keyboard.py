"""Move between entry boxes with the arrow keys."""
import streamlit.components.v1 as components

SCRIPT = """
document.addEventListener('keydown', function (e) {
  const el = e.target, key = e.key;
  if (!key.startsWith('Arrow') || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (!el.matches('input, textarea') || el.type === 'radio' || el.type === 'checkbox') return;
  if (el.getAttribute('aria-expanded') === 'true') return;      // open drop-down keeps its arrows
  const forward = key === 'ArrowRight' || key === 'ArrowDown';
  const sideways = key === 'ArrowLeft' || key === 'ArrowRight';
  // inside text, arrows move the cursor first and change box only at the edge
  if ((sideways || el.tagName === 'TEXTAREA') && el.type !== 'number' && el.selectionStart !== null) {
    if (el.selectionStart !== el.selectionEnd || el.selectionStart !== (forward ? el.value.length : 0)) return;
  }
  const area = el.closest('[role="dialog"]') || document.body;
  const place = x => x.getBoundingClientRect();
  const boxes = [...area.querySelectorAll('input:not([type=radio]):not([type=checkbox]):not([type=file]), textarea')]
    .filter(x => !x.disabled && x.offsetParent !== null)
    .sort((a, b) => (place(a).top - place(b).top) || (place(a).left - place(b).left));
  let next;
  if (sideways) {
    next = boxes[boxes.indexOf(el) + (forward ? 1 : -1)];
  } else {
    const here = place(el), gap = x => (place(x).top - here.top) * (forward ? 1 : -1);
    next = boxes.filter(x => gap(x) > 10)
      .sort((a, b) => (gap(a) - gap(b)) || Math.abs(place(a).left - here.left) - Math.abs(place(b).left - here.left))[0];
  }
  e.preventDefault();
  e.stopPropagation();
  if (next) next.focus();
}, true);
"""


def enable_arrow_keys():
    # added to the main page once, so it also works inside popups
    components.html(f"""<script>
    const page = window.parent.document;
    if (!page.getElementById('arrow-keys')) {{
        const tag = page.createElement('script');
        tag.id = 'arrow-keys';
        tag.textContent = {SCRIPT!r};
        page.head.appendChild(tag);
    }}
    </script>""", height=0)