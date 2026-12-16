from types import SimpleNamespace

from reqbot.templates import keyboard, render, user_placeholders


def make_user(**overrides):
    fields = {"id": 42, "first_name": "Ana", "last_name": None, "username": None}
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_render_fills_known_placeholders_and_keeps_the_rest():
    text = render("Hi {first_name}, welcome to {title}! {unknown} {", first_name="Ana", title="News")
    assert text == "Hi Ana, welcome to News! {unknown} {"


def test_mention_links_to_the_user():
    values = user_placeholders(make_user())
    assert values["mention"] == '<a href="tg://user?id=42">Ana</a>'
    assert values["id"] == "42"
    assert values["username"] == ""


def test_names_are_html_escaped():
    values = user_placeholders(make_user(first_name="<b>x</b>", last_name="&Co"))
    assert "<b>" not in values["mention"]
    assert values["first_name"] == "&lt;b&gt;x&lt;/b&gt;"
    assert values["full_name"] == "&lt;b&gt;x&lt;/b&gt; &amp;Co"


def test_username_gets_an_at_sign():
    assert user_placeholders(make_user(username="ana"))["username"] == "@ana"


def test_keyboard_is_none_without_buttons():
    assert keyboard(()) is None


def test_keyboard_keeps_rows():
    markup = keyboard(((("A", "https://a"), ("B", "https://b")), (("C", "https://c"),)))
    assert [[b.text for b in row] for row in markup.inline_keyboard] == [["A", "B"], ["C"]]
    assert markup.inline_keyboard[1][0].url == "https://c"
