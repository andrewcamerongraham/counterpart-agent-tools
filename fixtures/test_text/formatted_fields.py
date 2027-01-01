name, names = "Alice", ["Alice", "Bob"]
expected = f"header\n{name}\n"
raw = rf"header\n{name}\n"
joined = f"{'\n'.join(names)}\n"
