import textwrap


def render(name: str) -> str:
    """Render the title.

Preserved documentation.
"""
    return textwrap.dedent(f"""\
        title: {name}

          nested content
        """)
