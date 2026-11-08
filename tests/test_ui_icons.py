"""Panel symbols, tooltips and legend: browser tests (Playwright, headless) plus static checks on tokens and files."""
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.ui_server import serve
from thesis_agent.config import Settings

STATIC = Path(__file__).parent.parent / "thesis_agent" / "static"
PANEL_FILES = sorted((STATIC / "js" / "components" / "panel").glob("*.js")) + [
    STATIC / "js" / "views" / "icon-sheet.js", STATIC / "css" / "panel.css"]
REQUIRED = ["microphone", "keyboard", "speaker", "quote", "globe", "brain", "rules", "shield-check", "source",
            "calendar", "ear", "agenda", "cross", "check", "dots", "waveform", "gauge", "papers", "solver"]
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌀-⏿️‍←-⇿]")
T = 10_000
MOD = "/static/js/components/panel/"


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("icons")
    base, server, _ = serve(Settings(db_path=tmp / "t.db", cache_dir=tmp / "c"))
    yield base
    server.should_exit = True


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, base_url):
    ctx = browser.new_context(viewport={"width": 1000, "height": 800})
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.goto(base_url + "/#/icons")
    pg.wait_for_selector("[data-icon]")
    yield pg
    ctx.close()


def words(page):
    return page.evaluate(f"import('{MOD}words.js').then(m => m.WORDS)")


def test_every_icon_renders_as_svg_with_no_fill_colour_and_no_emoji(page):
    names = page.evaluate(f"import('{MOD}icons.js').then(m => m.ICON_NAMES)")
    assert set(REQUIRED) <= set(names)
    bad = page.evaluate("""async (names) => {
      const m = await import('%sicons.js'); const out = [];
      for (const n of names) {
        const s = m.icon(n); document.body.append(s);
        const parts = [...s.querySelectorAll('*')];
        const box = s.getBBox();
        if (!(s instanceof SVGElement) || s.getAttribute('viewBox') !== '0 0 24 24') out.push(n + ': viewBox');
        if (!parts.length || box.width < 4 || box.height < 4) out.push(n + ': empty');
        if (getComputedStyle(s).stroke === 'none' || s.getAttribute('stroke') !== 'currentColor') out.push(n + ': stroke');
        for (const p of [s, ...parts]) {
          const f = p.getAttribute('fill');
          if (f !== null && f !== 'none') out.push(n + ': fill ' + f);
          if (getComputedStyle(p).fill !== 'none') out.push(n + ': computed fill');
        }
        if (s.textContent.trim()) out.push(n + ': text');
        s.remove();
      }
      return out;
    }""" % MOD, names)
    assert bad == []
    assert not EMOJI.search(page.inner_text(".panel-sheet"))
    for f in (STATIC / "js" / "components" / "panel" / "icons.js", STATIC / "js" / "components" / "panel" / "words.js"):
        assert not EMOJI.search(f.read_text(encoding="utf-8")), f.name
    with pytest.raises(Exception):
        page.evaluate(f"import('{MOD}icons.js').then(m => m.icon('no-such-symbol'))")


def test_icon_sheet_page_lists_every_symbol_with_its_word_in_both_languages(page):
    w = words(page)
    assert set(REQUIRED) <= set(w)
    for name, pair in w.items():
        card = page.locator(f'[data-icon="{name}"]')
        assert card.count() == 1, name
        assert card.locator("svg").count() >= 1
        text = card.inner_text()
        assert pair["en"] in text and pair["de"] in text, name
        assert pair["en"].strip() and pair["de"].strip() and pair["en"] != pair["de"] or name in ("gauge",), name


def test_legend_opens_with_the_question_mark_button_and_closes_on_escape_returning_focus(page):
    w = words(page)
    btn = page.get_by_role("button", name=re.compile("legend|help|symbols", re.I)).first
    btn.focus()
    page.keyboard.press("Enter")
    dlg = page.locator("dialog[open]")
    dlg.wait_for()
    text = dlg.inner_text()
    for pair in w.values():
        assert pair["en"] in text and pair["de"] in text
    assert dlg.locator("svg").count() >= len(w)
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[open]", state="detached")
    assert page.evaluate("document.activeElement.getAttribute('data-testid')") == "legend-button"
    btn.click()  # mouse also works
    page.locator("dialog[open]").wait_for()
    page.keyboard.press("Escape")


def hover_target(page):
    t = page.locator('[data-testid="tip-target"]').first
    t.wait_for()
    return t


def tip(page):
    return page.locator('[role="tooltip"]')


def test_tooltip_appears_after_half_a_second_of_hover_not_before(page):
    assert page.evaluate(f"import('{MOD}tooltip.js').then(m => m.TIP_DELAY_MS)") == 500
    t = hover_target(page)
    t.hover()
    page.wait_for_timeout(250)
    assert not tip(page).is_visible()
    page.wait_for_timeout(550)
    assert tip(page).is_visible()
    assert tip(page).inner_text() == "Microphone"
    assert t.get_attribute("aria-label") == "Microphone"


def test_tooltip_hides_on_leave_and_on_press(page):
    t = hover_target(page)
    t.hover()
    tip(page).wait_for(state="visible", timeout=2500)
    page.mouse.move(5, 5)
    page.wait_for_selector('[role="tooltip"]', state="hidden")
    t.hover()
    tip(page).wait_for(state="visible", timeout=2500)
    page.mouse.down()
    assert not tip(page).is_visible()
    page.mouse.up()
    # a press during the wait cancels the pending tooltip
    page.mouse.move(5, 5)
    t.hover()
    page.mouse.down()
    page.wait_for_timeout(800)
    assert not tip(page).is_visible()
    page.mouse.up()


def test_tooltip_shows_at_once_on_keyboard_focus(page):
    t = hover_target(page)
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement.getAttribute('data-testid')")
    for _ in range(40):
        if focused == "tip-target":
            break
        page.keyboard.press("Tab")
        focused = page.evaluate("document.activeElement.getAttribute('data-testid')")
    assert focused == "tip-target"
    tip(page).wait_for(state="visible", timeout=300)  # far less than the hover delay
    assert tip(page).inner_text() == "Microphone"
    page.keyboard.press("Escape")
    assert not tip(page).is_visible()


def test_tooltip_follows_page_language_and_never_covers_the_symbol_and_stays_in_viewport(page):
    page.evaluate("document.documentElement.lang = 'de'")
    t = hover_target(page)
    t.hover()
    tip(page).wait_for(state="visible", timeout=2500)
    assert tip(page).inner_text() == "Mikrofon"
    tb, eb = tip(page).bounding_box(), t.bounding_box()
    assert tb["y"] >= eb["y"] + eb["height"] or tb["y"] + tb["height"] <= eb["y"]
    vp = page.viewport_size
    assert tb["x"] >= 0 and tb["x"] + tb["width"] <= vp["width"]
    # an element at the very bottom right: the tip goes above it and stays inside
    page.evaluate("""() => { const b = document.querySelector('[data-testid=tip-target]').cloneNode(true);
      b.dataset.testid = 'edge'; b.style.position = 'fixed'; b.style.right = '0'; b.style.bottom = '0'; document.body.append(b);
      import('/static/js/components/panel/tooltip.js').then(m => m.attachTip(b, {en: 'A rather long word for the edge', de: 'Ein recht langes Wort'})); }""")
    e = page.locator('[data-testid="edge"]')
    e.hover()
    tip(page).wait_for(state="visible", timeout=2500)
    tb, eb = tip(page).bounding_box(), e.bounding_box()
    assert tb["y"] + tb["height"] <= eb["y"] and tb["x"] + tb["width"] <= vp["width"] and tb["y"] >= 0


def test_tooltip_fade_is_off_with_reduced_motion(browser, base_url):
    ctx = browser.new_context(reduced_motion="reduce")
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.goto(base_url + "/#/icons")
    pg.wait_for_selector("[data-icon]")
    pg.locator('[data-testid="tip-target"]').first.focus()
    pg.keyboard.press("Shift+Tab")
    pg.keyboard.press("Tab")
    tip(pg).wait_for(state="visible")
    assert pg.evaluate("getComputedStyle(document.querySelector('[role=tooltip]')).animationName") == "none"
    ctx.close()


def test_knob_positions_have_their_own_words(page):
    pos = page.evaluate(f"import('{MOD}words.js').then(m => m.POSITION_WORDS)")
    for key in ("lang-en", "lang-de", "lang-auto", "mode-rules", "mode-think", "mode-plan", "state-ready",
                "state-listening", "state-thinking", "state-speaking", "coming-soon"):
        assert pos[key]["en"] and pos[key]["de"], key
    assert pos["lang-en"]["en"] == "English" and pos["lang-de"]["en"] == "German"
    assert len({pos[k]["en"] for k in pos}) == len(pos)


def test_every_symbol_only_control_has_an_accessible_name(page):
    bad = page.evaluate("""() => [...document.querySelectorAll('button, [role=button], [role=slider], [tabindex], a')]
      .filter(e => !(e.getAttribute('aria-label') || e.textContent.trim())).map(e => e.outerHTML.slice(0, 80))""")
    assert bad == []
    # every drawn symbol is hidden from screen readers: the control carries the name
    assert page.evaluate("[...document.querySelectorAll('[data-icon] svg, button svg')].every(s => s.getAttribute('aria-hidden') === 'true')")
    page.locator('[data-testid="legend-button"]').click()
    page.locator("dialog[open]").wait_for()
    assert page.evaluate("""[...document.querySelectorAll('dialog button')].every(e => e.getAttribute('aria-label') || e.textContent.trim())""")
    assert page.locator("dialog[open]").get_attribute("aria-labelledby")


# ---- static checks ----

def _props(block):
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block))


def _theme_tokens():
    css = (STATIC / "css" / "tokens.css").read_text(encoding="utf-8")
    light = _props(re.search(r":root\s*\{(.*?)\}", css, re.S).group(1))
    dark = _props(re.search(r":root\[data-theme=\"dark\"\]\s*\{(.*?)\}", css, re.S).group(1))
    media = _props(re.search(r"prefers-color-scheme: dark\)\s*\{\s*:root:not\(\[data-theme=\"light\"\]\)\s*\{(.*?)\}", css, re.S).group(1))
    return light, {**light, **dark}, {**light, **media}


def _lum(hexv):
    h = hexv.strip().lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PAIRS = [("--panel-ink", "--panel-surface", 4.5), ("--panel-ink-2", "--panel-surface", 4.5),
         ("--panel-accent", "--panel-surface", 4.5), ("--panel-accent", "--panel-btn-base", 4.5),
         ("--panel-btn-ink", "--panel-btn-face", 4.5), ("--panel-ink", "--panel-btn-base", 4.5),
         ("--panel-line", "--panel-surface", 1.2), ("--panel-edge", "--panel-surface", 3.0),
         ("--panel-edge", "--panel-btn-base", 3.0)]


def test_panel_tokens_meet_wcag_aa_contrast_in_both_themes():
    light, dark, dark_media = _theme_tokens()
    assert dark == dark_media
    for theme in (light, dark):
        for fg, bg, need in PAIRS:
            assert _contrast(theme[fg], theme[bg]) >= need, (fg, bg, theme[fg], theme[bg])
    assert light["--panel-accent"] != dark["--panel-accent"] and dark["--panel-accent"].lower() == "#5ad1ff"
    assert "--panel-line" in light


def test_panel_files_contain_no_emoji_and_no_literal_colours_outside_tokens():
    assert len(PANEL_FILES) >= 6
    for f in PANEL_FILES:
        text = f.read_text(encoding="utf-8")
        assert not EMOJI.search(text), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
    body = re.sub(r"@media[^{]*\{", "{", css)
    assert not re.findall(r"(?<![\w.-])(?:\d*\.\d+|\d+(?:px|em|rem|vh|vw|fr|s|ms))(?:px|em|rem|vh|vw|fr)?\b|\d+%", re.sub(r"var\([^)]*\)", "", body)), \
        "move sizes into tokens.css"
    for f in PANEL_FILES:
        t = f.read_text(encoding="utf-8")
        assert "innerHTML" not in t and "insertAdjacentHTML" not in t, f.name


def test_panel_css_uses_only_the_two_palette_families():
    light, dark, _ = _theme_tokens()
    css = (STATIC / "css" / "panel.css").read_text(encoding="utf-8")
    assert not re.search(r"(?<![\w-])(white|black|red|blue|green|gray|grey|yellow|orange|purple|amber)(?![\w-])",
                         re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    used = set(re.findall(r"var\((--[\w-]+)", css))
    assert used and all(u.startswith("--panel-") for u in used if u not in light) is True
    assert used <= set(light), used - set(light)
    assert not any(u in used for u in ("--ok-bg", "--warn-bg", "--lock-bg", "--rec-bg", "--accent"))
    for theme in (light, dark):
        accent = theme["--panel-accent"].lower()
        for k, v in theme.items():
            if k.startswith("--panel-") and re.fullmatch(r"#[0-9a-fA-F]{6}", v.strip()) and v.strip().lower() != accent:
                h = v.strip().lstrip("#")
                ch = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
                assert max(ch) - min(ch) <= 12, f"{k} {v} is neither graphite/white nor the accent"
        r, g, b = (int(accent[i:i + 2], 16) for i in (1, 3, 5))
        assert b > g > r  # one accent: blue


def test_tooltip_restarts_its_timer_per_symbol_without_flicker(page):
    page.evaluate("""() => { const a = document.querySelector('[data-testid=tip-target]'); const b = a.cloneNode(true);
      b.dataset.testid = 'second'; a.after(b);
      import('/static/js/components/panel/tooltip.js').then(m => m.attachTip(b, {en: 'Second word', de: 'Zweites Wort'})); }""")
    a, b = hover_target(page), page.locator('[data-testid="second"]')
    a.hover()
    page.wait_for_timeout(300)
    b.hover()
    page.wait_for_timeout(300)  # 600 ms since the first symbol, but only 300 on the second
    assert not tip(page).is_visible()
    tip(page).wait_for(state="visible", timeout=2000)
    assert tip(page).inner_text() == "Second word"


def _tab_to(page, selector_last):
    for _ in range(80):
        page.keyboard.press("Tab")
        if page.evaluate("(sel) => document.activeElement === document.querySelector(sel)", selector_last):
            return
    raise AssertionError("never reached " + selector_last)


def test_focus_tooltip_survives_the_scroll_that_tab_causes(browser, base_url):
    ctx = browser.new_context(viewport={"width": 600, "height": 400})
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.goto(base_url + "/#/icons")
    pg.wait_for_selector("[data-icon]")
    last = '[data-icon]:last-of-type [tabindex="0"]'
    pg.evaluate("document.querySelectorAll('.panel-grid [data-icon]').forEach((c, i, all) => { if (i === all.length - 1) c.querySelector('[tabindex]').id = 'last-sym'; })")
    assert pg.evaluate("document.querySelector('#last-sym').getBoundingClientRect().top") > 400
    _tab_to(pg, "#last-sym")
    pg.wait_for_timeout(600)
    assert tip(pg).is_visible()
    tb = tip(pg).bounding_box()
    assert 0 <= tb["y"] and tb["y"] + tb["height"] <= 400 and 0 <= tb["x"] and tb["x"] + tb["width"] <= 600
    ctx.close()


def test_tooltip_inside_the_legend_dialog_is_visible(page):
    page.locator('[data-testid="legend-button"]').click()
    dlg = page.locator("dialog[open]")
    dlg.wait_for()
    # the close button is focused (keyboard-style focus via Tab round trip), so its word shows inside the dialog
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    tip(page).wait_for(state="visible", timeout=1000)
    assert tip(page).inner_text() == "Close"
    assert page.evaluate("document.querySelector('[role=tooltip]').closest('dialog') !== null")
    page.keyboard.press("Escape")


def test_touch_long_press_shows_the_tooltip_and_release_hides_it(page):
    t = hover_target(page)
    t.dispatch_event("pointerdown", {"pointerType": "touch", "bubbles": True})
    page.wait_for_timeout(250)
    assert not tip(page).is_visible()
    tip(page).wait_for(state="visible", timeout=2000)
    t.dispatch_event("pointerup", {"pointerType": "touch", "bubbles": True})
    assert not tip(page).is_visible()


def test_hover_tooltip_hides_on_scroll(page):
    hover_target(page).hover()
    tip(page).wait_for(state="visible", timeout=2500)
    page.evaluate("document.dispatchEvent(new Event('scroll'))")
    assert not tip(page).is_visible()


def test_retitle_tips_updates_accessible_names_after_a_language_change(page):
    t = hover_target(page)
    assert t.get_attribute("aria-label") == "Microphone"
    page.evaluate("document.documentElement.lang = 'de'")
    page.evaluate(f"import('{MOD}tooltip.js').then(m => m.retitleTips())")
    assert t.get_attribute("aria-label") == "Mikrofon"


def test_tooltip_hides_when_its_symbol_is_removed_from_the_page(page):
    hover_target(page).hover()
    tip(page).wait_for(state="visible", timeout=2500)
    page.evaluate("document.querySelector('[data-testid=tip-target]').remove()")
    page.wait_for_selector('[role="tooltip"]', state="hidden", timeout=1000)
