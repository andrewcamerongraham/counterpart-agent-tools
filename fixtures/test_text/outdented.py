def render(name: str) -> str:
    _plain = """first
second
    """
    _raw = r"""first
        second
"""
    return f"""hello {name}
goodbye
"""
