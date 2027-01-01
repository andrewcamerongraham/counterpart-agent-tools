first: str
first = "a\nb\n"  # test-text: allow exact line breaks
second = "a\nb\n"  # test-text: allow
third = "# test-text: allow fake\na\nb"


def render() -> str:
    # test-text: allow whitespace is under test
    return """title
body
"""
