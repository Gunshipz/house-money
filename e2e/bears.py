"""Choosing a bear, the step between joining and "You're in!". The page asks in the lobby and before a game, never during one."""


def pick(pg):
    """Takes the first free head."""
    pg.locator("#app .head:not([disabled])").first.click()
    pg.click("#mybear .go:not([disabled])")


def pick_if_asked(pg):
    """For a join that may be refused, or land in the middle of a game."""
    try:
        pg.wait_for_function("document.body.className !== 'join' || !!document.querySelector('.err:not(:empty), button.age')", timeout=2500)
    except Exception:  # the join is still on its way: the test that slowed it down looks after itself
        return
    if pg.evaluate("document.body.className === 'pick'"):
        pick(pg)
