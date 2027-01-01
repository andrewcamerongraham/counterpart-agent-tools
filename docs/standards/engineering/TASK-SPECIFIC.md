<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Engineering · Task-specific standards

[Shared standards](../README.md)

## Plugins for a host application

You need this section if your code runs inside another program, such as an editor or a drawing application. That program is called the host.

### 1. Keep code that needs the host short and separate

Code that can run only inside the host is hard to test. Move the real work into ordinary functions and classes.

```python
# Bad: the work is in the host's script, and it fails if no folder is set
def on_file_saved(path: Path) -> None:
    shutil.copy(path, app.backup_folder)


# Good: the script fills in the missing value, and the hook makes one call
def main(app: DrawingApp) -> None:
    hooks = HookRegistry(backup_folder=app.backup_folder or Path("backups"))

    def on_file_saved(path: Path) -> None:
        hooks.run_file_saved(path)

    app.on_file_saved(on_file_saved)
```

- A hook is a function that the host calls. Give each hook only one call, to the object that holds your hooks, and name it after the host event.
- In the outer script, handle missing host values before calling code that needs them. Raise if a required value is absent.
- Put data that only one host needs in a subclass for that host, not in the base class.

[Hexagonal Architecture](https://alistair.cockburn.us/hexagonal-architecture/) · [Class type assignability](https://typing.python.org/en/latest/spec/class-compat.html)

### 2. Test every way the program runs, including inside its host

A plugin can pass every separate test and still fail to load in the host. Calling your own callback does not show that the host ever calls it.

- Use the requirement to decide which tests need the real program. For work involving a host, include a requirement that only a run inside it can meet.
- Start the host and perform the operation with real test data. When the requirement names a host API, import it in the host’s own Python interpreter for this test. Reject substitutes for this test. Checks of the code alone cannot prove the operation ran.
- Make the host trigger your callback, then check something you can observe, such as a recorded log event. Avoid relying on incidental wording.
- If the program runs both with and without windows, test both. Reproduce a fault in the interface through the real buttons and menus.

[Testing Overview](https://abseil.io/resources/swe-book/html/ch11.html) · [The Practical Test Pyramid](https://martinfowler.com/articles/practical-test-pyramid.html) · [How to manage logging](https://docs.pytest.org/en/stable/how-to/logging.html)

### 3. Log user errors and problems with required data, show a dialog when possible, then raise

A dialog alone is never seen when a script runs the program without windows. A log message alone lets the program continue without something it needs.

- If the user makes a mistake or required data is missing or invalid, log the problem, show a dialog if a graphical interface exists, then raise an error.
- Say in the message how to correct the problem, for example "Set project_folder in settings.toml, then try again."
- Never fill in a default for something that is required.
- For example, in a Qt Widgets application you can check whether `isinstance(QApplication.instance(), QApplication)` is true.

[PySide6.QtWidgets.QApplication](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QApplication.html) · [logging — Logging facility for Python](https://docs.python.org/3/library/logging.html)

### 4. Register event handlers in a function that is safe to call twice

A handler is a function that runs when an event happens. Never register handlers when importing a module. The caller must be able to choose when. If it is registered twice, it runs twice for each event.

```python
# Bad: runs on import, and adds a second copy if the module is reloaded
order_saved.handlers.append(send_receipt)


# Good: the caller decides when, and repeating it changes nothing
def register_handlers() -> None:
    if send_receipt not in order_saved.handlers:
        order_saved.handlers.append(send_receipt)
```

- When you restore handlers after removing them, also add only the missing ones.
- Use a set for hashable handlers when duplicate registrations must have no effect and order does not matter.

[Signals](https://docs.djangoproject.com/en/5.2/topics/signals/) · [Built-in Types](https://docs.python.org/3/library/stdtypes.html)

### 5. Stop a handler from triggering itself

If a handler for "order changed" changes the order, it causes the same event again and can loop forever. Pause the handler that would trigger itself while it writes.

```python
class Handlers:
    def __init__(self) -> None:
        self._is_paused = False

    @contextlib.contextmanager
    def paused(self) -> Generator[None]:
        was_paused = self._is_paused
        self._is_paused = True
        try:
            yield
        finally:
            self._is_paused = was_paused
```

- Check the paused state before you run any handler.
- Afterward, restore the earlier state, even if the write failed. Do not just switch handlers on, because outer code may have paused them too.
- Skip a write that would change nothing.

[contextlib — Utilities for with-statement contexts](https://docs.python.org/3/library/contextlib.html)

### 6. Run a batch action once, even when an event arrives for every item

If importing 500 orders sends 500 events, a handler that emails a summary must still send one email. Record that the action has run for this batch, and check that record first.

[Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)

### 8. Test that a workaround is necessary and detect when it can be removed

If a vendor loses metadata when saving a file, test the same round trip twice. Use a disposable copy and link the test to the vendor’s defect report.

- Without the workaround, assert that the vendor preserves the metadata. Confirm the exact known failure first. In pytest, mark this small test with `@pytest.mark.xfail(strict=True, raises=AssertionError, reason="Vendor drops metadata")`. Keep unrelated checks out of it. If other defects could produce the same exception, check for the precise known symptom before treating it as expected.
- With the workaround, verify through the normal entry point that the data survives. This test must pass.
- Run both tests when upgrading. An unexpected success fails the suite and prompts a check of every supported version. Remove the workaround when none needs it. Keep the regression test.
- If only reading is safe, reject every write with an error such as `io.UnsupportedOperation`. Test that refusal too.

[pytest expected failures](https://docs.pytest.org/en/stable/how-to/skipping.html)

## Generating code and configuration files

You need this section if your program writes Python, TOML, INI or JSON, or changes a system to match a description.

### 9. Pass values to an existing script instead of writing a new one

With a script in the repository, you can review the exact code before it runs.

```python
# Bad: the apostrophe in "Ana O'Neil" breaks the code
subprocess.run([sys.executable, "-c", f"print('Hello {customer}')"], check=True)

# Good: the name arrives as an ordinary argument
subprocess.run([sys.executable, "greet_customer.py", customer], check=True)
```

- Generate Python only if a script with arguments cannot do the job.
- Let a generated script do only two things: import a module from the repository and call one function.

### 11. Quote each part of a TOML key separately

In TOML, a dot starts a new level. If you join names yourself, a shop called `north.east` becomes a table `north` with `east` inside it.

```python
_PLAIN_KEY = re.compile(r"[A-Za-z0-9_-]+")

# Bad: writes [shops.north.east], which is three levels
header = f"[shops.{shop}]"


# Good: writes [shops."north.east"], which is two levels
def format_key_part(name: str) -> str:
    if _PLAIN_KEY.fullmatch(name):
        return name
    return json.dumps(name, ensure_ascii=False).replace("\x7f", "\\u007f")


header = f"[shops.{format_key_part(shop)}]"
```

- Keep a key path as a list of names. Use one function for every name, including fields added at runtime. Quote names that TOML cannot accept as bare keys, then join the parts with dots.
- Sort by the original names, so that quotes do not change the order.

[TOML specification](https://toml.io/en/v1.0.0)

### 13. Preserve significant INI key case and normalize extensions when choosing a parser

`ConfigParser` changes every key to lowercase, so `ApiKey` comes back as `apikey`. An exact comparison of extensions rejects `orders.JSON`, although it holds the same kind of data as `orders.json`.

```python
class CaseKeepingParser(configparser.ConfigParser):
    @override
    def optionxform(self, optionstr: str) -> str:
        return optionstr


is_json = path.suffix.removeprefix(".").lower() == "json"
```

- Where case matters, read and write with the same `ConfigParser` subclass whose `optionxform` method returns each key unchanged.
- When the extension selects the parser, ignore case and the leading dot.

[configparser — Configuration file parser](https://docs.python.org/3/library/configparser.html) · [pathlib — Object-oriented filesystem paths](https://docs.python.org/3/library/pathlib.html)

### 15. Prefer describing the result and letting ordinary code work out the steps

A short description of the result is easy to compare and review. Keep changes easy for both people and models to spot.

```yaml
# Bad: a list of steps
- add column "paid" to orders
- remove column "status" from orders

# Good: the result
orders:
  columns: [id, total, paid]
```

- For this approach, have the model write the description. Ordinary code, which gives the same result every time, makes the changes.
- Change only what differs from the description.

[Controllers](https://kubernetes.io/docs/concepts/architecture/controller/)

## Web services

You need this section if you call a web service or run one.

### 16. Raise an error for every HTTP status of 400 or higher

The status tells the caller whether to correct the request or try again later. If you ignore it, you may treat an error page as real data.

```python
class HttpError(Exception):
    def __init__(self, message: str, status: int, content: bytes) -> None:
        super().__init__(message)
        self.status = status
        self.content = content


if response.status >= http.HTTPStatus.BAD_REQUEST:
    raise HttpError("Could not fetch the order", response.status, response.read())
```

- For every response with status 400 or higher, raise an error. Use one exception class that holds the message, status and response content.
- When deciding how to recover, distinguish request problems (400–499) from service failures (500–599).
- When you run a service, return 400–499 only for a problem with the request, such as a missing order number. Return 500–599 only for a failure of your own, such as a database that is down.

[http — HTTP modules](https://docs.python.org/3/library/http.html)

## Long-running and background jobs

You need this section if your code runs for a long time, runs in the background, or sends work to other machines or threads.

### 17. Make a long task safe to stop and restart

A long task will sometimes be interrupted. It must continue from where it stopped, without doing something twice, such as charging a customer again.

```python
# Bad: a restart charges everyone again
for order in orders:
    charge(order)

# Good: progress is saved, and the payment service ignores a repeated key
for order in orders:
    if order.id in completed:
        continue
    charge(order, idempotency_key=order.id)
    completed.add_and_save(order.id)
```

- Save progress as you go. Make each step safe to repeat, because the program can stop between doing the work and saving that it was done.
- Run long tasks in the background.

[Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)

### 18. Retry only when the earlier attempt can no longer be running

Two attempts at once can do the same work twice or overwrite each other's results.

- After a restart, before retrying, match the recorded attempt to the worker that ran it and to the machine or environment it ran in. If the records disagree, stop.
- Keep the results that are complete, and retry only the unfinished work.
- Stay within the project's retry limit.
- If you cannot read a job's test output, keep it and record what kind of failure it was.

### 19. Check everything a job needs before the work starts

A wrong setting then stops the job at the start, not an hour into the work. Work sent to a service that is not ready can be lost.

```python
# Good: the error says what state the service was in
def submit(queue: PrintQueue, order: Order) -> None:
    if queue.state != QueueState.READY:
        raise QueueStateError(
            f"Print queue is {queue.state!r}, expected {QueueState.READY!r}"
        )
    if order.number in queue.submitted:
        raise ValueError(f"Order {order.number!r} is already in the queue")
    queue.add(order)
```

- Do all setup and checks in one step, and stop at the first check that fails.
- If you change a module used to serialize or submit jobs, test with a real submission. Check that the worker can unpack the job and import the changed code.
- Before scheduling a batch or a single item, check that the service is ready. If it is not, raise an error with the state you found. Prevent duplicate runs.
- Before sending the job, check that all inputs are available on the worker. Check packages once per job. If one exists only on your machine, refuse to send the job.
- A package installed with `pip install -e` only points to your source folder. Rebuild it from a place that workers can read.

[The Twelve-Factor App — III. Config](https://12factor.net/config) · [Role of Release Engineer and Best Practices](https://sre.google/sre-book/release-engineering/)

### 20. Give overlapping runs separate build folders and shell environments

Runs that overlap must keep everything they write separate, or one can overwrite the other. Never use one build folder for two branches.

```bash
# Bad: both branches build into the same folder
build --output /shared/builds/invoices

# Good: each branch and run has its own
build --output "/shared/builds/invoices/$branch/$run_id"
```

- Put the folder where every worker can read it, and confirm that before you submit the job. Do not use someone's home folder or a place where other software is installed.

[Role of Release Engineer and Best Practices](https://sre.google/sre-book/release-engineering/)

### 21. Record each failed item and continue with independent items in the batch

One bad invoice should not stop the others. Do this only when the items do not depend on each other.

```python
failures: dict[str, str] = {}
for invoice in invoices:
    try:
        send(invoice)
    except DeliveryError as error:
        failures[invoice.id] = str(error)
save_for_retry(failures)
```

- Save enough about each failure to retry it later.

[Handling errors for an SQS event source in Lambda](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)

### 22. Measure complete runs to choose the number of workers

More workers can be slower if they all wait for the same disk or database. Time the whole job with, for example, 2, 4 and 8 workers. Leave some of the machine free for people who are using it.

[Improve and Optimize Data Processing Pipelines](https://sre.google/workbook/data-processing/)

### 23. Make a background job leave the same results as doing the work immediately

Callers should not need to know which way the work ran. The job's target can also change or disappear while the job runs.

```python
# Bad: this order may be out of date when the job finishes
def finish_job(order: Order, total: Decimal) -> None:
    order.total = total


# Good: find the order as it is now
def finish_job(order_id: str, total: Decimal, orders: OrderStore) -> None:
    order = orders.get_order(order_id)
    order.total = total
```

- Save a lasting reference to the target and look it up again before applying the result. Prefer deriving the key. Never rely on an ID regenerated at restart. If IDs repeat across branches or versions, save the complete lookup key, including the branch and version.
- Match every effect of the immediate operation. For example, if it registers expected outputs and copies data to each work item, the background job must do both too.

[AIP-180: Backwards compatibility](https://google.aip.dev/180) · [Improve and Optimize Data Processing Pipelines](https://sre.google/workbook/data-processing/)

### 24. Record what the program is about to do, where, and for whom

If a copy fails and you logged nothing first, nobody knows which files were involved.

```python
# Good: a named, timed record of the action (a span), and both paths logged first
with tracer.start_as_current_span("export_invoice"):
    _LOGGER.info("Copying %s to %s", source.resolve(), target.resolve())
    shutil.copy(source, target)
```

- For significant user actions, consider a named tracing span that records the start and end. Logging the resolved destination before acting can help diagnose failures. For a copy, include both paths.
- For routine callbacks, consider a debug message naming the action and object.
- Attach job and task IDs to the work item as soon as they are known, before it runs. Keep later items from inheriting those IDs so a failure leads to the right log.
- If the job system loses the identity of the person who submitted the work, pass the authorized user's identity to the job explicitly.
- Never put secrets in any field.

[Instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/) · [Logging cookbook](https://docs.python.org/3/howto/logging-cookbook.html)

#### Record how an operation ended

For work that runs independently, link the start and finish with one identifier. Record the result, duration and relevant resource use. If completion cannot be confirmed, report it as unknown. Keep secrets out of the record.

A start message alone cannot distinguish a finished job from an interrupted one.

**Example** — A worker starts a 200-file export and disconnects after 80 files. Show the last confirmed count and the missing completion record. Count the export as successful only after verifying the full result.

[OpenTelemetry · Traces](https://opentelemetry.io/docs/concepts/signals/traces/)

### 25. When threads share a local SQLite file, give each its own connection

By default, Python raises an error if you use an SQLite connection in a thread that did not create it.

```python
# Good: each worker thread calls this and gets its own connection
def save_orders(order_ids: Iterable[str], *, timeout_seconds: float) -> None:
    with contextlib.closing(
        sqlite3.connect("orders.db", timeout=timeout_seconds)
    ) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        for order_id in order_ids:
            with connection:
                connection.execute("INSERT INTO orders VALUES (?)", (order_id,))
```

- Turn on write-ahead logging (`WAL`), which lets threads read while another one writes.
- Plan for only one writer at a time. Pass the configured timeout in seconds to limit how long another writer waits.
- Use a local filesystem that supports this mode and run all programs using the file on that machine. Write-ahead logging does not work over a network drive.

[sqlite3 — DB-API 2.0 interface for SQLite databases](https://docs.python.org/3/library/sqlite3.html) · [Write-Ahead Logging](https://sqlite.org/wal.html)

### Make incomplete output recognizable

Fit output to the destination. Give people a clear indication when a view has been shortened and tell them where to get the full result. A consumer that needs the complete result must check for completion before acting.

The last visible entry can look like the last actual entry.

**Example** — Show the first 20 of 63 errors and link to the full report. If a transfer stops before all 63 arrive, the importer must refuse to mark the report complete.

[RFC 9112 · Incomplete messages](https://www.rfc-editor.org/rfc/rfc9112.html)

## Language models and agent runners

You need this section if your program calls a language model, or if you build or configure the tools that run AI agents.

### 26. Never treat a model’s cut-off reply as a result

A model stops when it reaches its token limit, which caps the length of its reply. The text may look complete when it is not. If the limit cut the reply off, retry once with a higher limit. Never store the partial reply as a result.

### 30. Rerun the original task after you change an agent's instructions

Reading new instructions does not tell you whether an agent will act differently.

- After you change a skill, a prompt, an automatic check or a rule in the program that runs the agents, run the whole process again on the original ticket. Check that the behavior changed.
- To show the effect of one instruction, reproduce the failure with production settings. Then add only that instruction and show that the run succeeds.

[Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents)

### 31. Get a person's approval for every query an AI agent makes on sensitive data

One general approval would let the agent read things that nobody expected. Approval to count customers must not also let it list their addresses.

- Before you connect the agent, enforce access limits in the service that holds the data.
- Show the responsible person each proposed query, and wait for approval of that exact query. If the answer is no, or there is no answer, deny access.
- You do not need this approval for a command-line tool that only the owner can use and no agent can reach.

[Human-in-the-loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)

## Shared data and records

You need this section if you design stored data, keep its history, or combine data from several sources.

### 38. Keep the data format separate from where the data is stored

You can then change the format or the location without changing the code that loads and saves.

```python
# Bad: every caller is tied to JSON and to a local file
def save_order(order: Order, path: Path) -> None:
    path.write_text(json.dumps({"id": order.id}), encoding="utf-8")


# Good: one object for the format, and one for the location
@attrs.frozen
class Store[T]:
    _codec: Codec[T]
    _storage: Storage
    _item_type: type[T]

    def save(self, item: T) -> None:
        self._storage.write(self._codec.encode(item))

    def load(self) -> T:
        return self._codec.decode(self._storage.read(), self._item_type)
```

- Pass the codec, storage and type to load into the constructor. Accept a converter for custom types. The codec only turns data into bytes and back. The storage only reads and writes bytes.
- Access stored data only through typed load and save methods that hide field names and encoding details.
- Register custom conversions on a fresh converter, such as `cattrs.Converter()`. Changing a cached converter would affect every caller.

[Hexagonal Architecture](https://alistair.cockburn.us/hexagonal-architecture/) · [Customizing (Un-)structuring](https://catt.rs/en/stable/customizing.html)

### 40. In shared data, use published names before you invent your own

Other people's tools already understand published names. For example, use `dcterms:created` from Dublin Core for a creation date instead of inventing `madeOn`. Keep custom types few. Define one only when your application must make a distinction that no published name makes.

[Data on the Web Best Practices](https://www.w3.org/TR/dwbp/)

### 41. Distinguish things with their own identity from the properties that describe them

Use a class for something with its own identity and relationships, such as a customer. Use properties for details that only describe it, such as a file’s size.

```python
# Good: formats are fixed, while users choose their own labels
class DocumentFormat(StrEnum):
    PDF = "pdf"
    HTML = "html"


@attrs.frozen
class Document:
    id: str
    size_bytes: int
    format: DocumentFormat
    labels: frozenset[str]
```

- If several sources describe the same thing, combine them into one record per user. A customer in both the email list and the order system is one customer.
- Labels that people type freely are properties too. Turn one into an official term only after people have agreed on one meaning for it.

[Data on the Web Best Practices](https://www.w3.org/TR/dwbp/) · [PROV-DM: The PROV Data Model](https://www.w3.org/TR/prov-dm/)

### 42. Mark guessed values as guesses, and let users correct them

If a program works out a customer's language from their address, the result can be wrong. Without a mark, such as an `inferred: bool` field, it looks like something the customer told you.

[PROV-DM: The PROV Data Model](https://www.w3.org/TR/prov-dm/)

### 43. Store when a fact was true, not only what is true now

If you overwrite a fact, you can no longer say what was true last year.

```python
# Bad: the previous supplier is lost
shop.supplier = "Northwind"


# Good: each period is kept
@attrs.frozen
class Period:
    start: date
    end: date | None  # None means it still holds

    def contains(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day < self.end)


@attrs.frozen
class SupplierContract:
    id: str
    shop: str
    supplier: str
    periods: tuple[Period, ...]
```

- Start with dates on the relationship. If a relationship can end and resume, you may give it its own ID and record several periods. Include each start and exclude its end.
- To find the current state, look for relationships that have started and have no end date. If you store that answer, update it whenever a relationship starts or ends.
- Never merge two different things into one record, even when one replaces the other. Give each its own dated relationship.
- Create a separate event record only when you need details of the change itself, such as who approved it.
- A file can support a dated fact. Never infer the current state from its contents, name or folder alone.

[PROV-DM: The PROV Data Model](https://www.w3.org/TR/prov-dm/) · [Time Ontology in OWL](https://www.w3.org/TR/owl-time/)

### 44. Save each edit as a new version, and never change an old one

If old versions can change, you cannot trust the history or compare two versions.

- Give each new version a higher number than the last one on the same branch for the same context. Return it to the caller.
- Store the parent branch and version on each new version so that a later merge can find the common ancestor.

[git diff](https://git-scm.com/docs/git-diff) · [PROV-DM: The PROV Data Model](https://www.w3.org/TR/prov-dm/)

### 45. Identify a source file by a hash of its contents, not by its path

A path stops working when the file moves. A SHA-256 digest is a short code calculated from the contents, so it still matches.

```python
# Bad: this link breaks if the file moves
summary = Summary(text=text, source=str(path))

# Good
with path.open("rb") as file:
    digest = hashlib.file_digest(file, "sha256").hexdigest()
summary = Summary(text=text, source_sha256=digest)
```

- Store the digest in every record made from the source. Use it to skip content you already imported.
- If the source is gone, keep each derived record, including any summary, and mark the source as missing.
- If only a lower-quality copy exists, such as a small version of a photo, add it to the index. Record where it came from, and mark it to be replaced later.

[hashlib — Secure hashes and message digests](https://docs.python.org/3/library/hashlib.html) · [PROV-DM: The PROV Data Model](https://www.w3.org/TR/prov-dm/)

## Building and shipping packages

You need this section if you release a package, or deliver a Python product to other machines.

### 46. Use the language’s packaging tools and keep versions consistent across bundles

A second packaging system repeats the list of dependencies, and the two lists can disagree. If you ship several bundles (groups of packages) and each chooses its own versions, they can contain different versions of the same library.

```bash
# Bad: each bundle chooses its own versions
uv pip install --target bundles/app invoices
uv pip install --target bundles/libraries requests

# Good: one lock file and one environment, then copy packages into bundles
uv sync --locked --no-editable
uv run --no-sync python split_bundles.py .venv bundles/
```

- Use the language’s own packaging tools, such as `uv build`. Keep dependency versions in the native tools. Do not replace them with a wrapper for every package in another packaging system. Wrapping just the internal packages still duplicates work.
- Resolve all dependency versions for the whole product before splitting it into bundles. One option for Python is to install the product and its dependencies in one virtual environment from one lock file, then use explicit rules to fill each bundle from that environment.

[Using workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/) · [build](https://build.pypa.io/en/stable/)

### 47. Consider splitting bundles by how often packages change

When small edits often cause large rebuilds, weigh the time saved against the extra work of managing more bundles. For a workspace (one repository that holds several packages), one possible split uses three bundles.

| Bundle | Contents |
|---|---|
| Release | The code you are releasing |
| Workspace | Other packages from the workspace that it uses |
| External | Libraries from outside |

- Keep your own packages out of the external bundle.
- Outside a workspace, you could separate the project code, dependencies chosen by a project filter and the remaining dependencies.
- When one of your packages changes, rebuild every bundle that contains it. Otherwise that bundle ships old code.

[Optimize cache usage in builds](https://docs.docker.com/build/cache/optimize/) · [Using workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/)

### 49. Ship only the parts and versions that your users need

Every extra part brings its own dependencies, and every extra Python version or operating system is another build to run.

- Split a large shared library into parts that can be installed separately. A tool that only reads invoices should not have to install PDF printing.
- Consider limiting builds to the combinations of Python version and operating system each package needs.
- Give each project, and each Python version it supports, its own test command. A shared command can pass while one of them was never tested.

[Concise Guide for Evaluating Open Source Software](https://best.openssf.org/Concise-Guide-for-Evaluating-Open-Source-Software) · [Running variations of jobs in a workflow](https://docs.github.com/en/actions/using-jobs/using-a-matrix-for-your-jobs) · [Good Integration Practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html)

### 50. If you ship the environment as a package, generate its files again at the start of every build

A build that starts from old files ships old dependencies. Have a commit hook start the build task when someone edits the dependencies, so nobody has to remember to run it.

[Using uv with pre-commit](https://docs.astral.sh/uv/guides/integration/pre-commit/)

### 51. Resolve configurable folders through the application’s shared settings

A folder that works on one machine may be unsuitable on another. Let the operator override the default without editing code.

```python
@attrs.frozen(kw_only=True)
class Settings:
    cache_folder: Path

    @classmethod
    def from_environment(cls) -> Self:
        folder = os.environ.get("INVOICE_CACHE_FOLDER")
        if folder is None:
            _LOGGER.info("Using the default cache folder")
            return cls(cache_folder=Path.home() / ".cache" / "invoices")
        if not folder.strip():
            raise ValueError("Set INVOICE_CACHE_FOLDER to a folder or unset it")
        _LOGGER.info("Using INVOICE_CACHE_FOLDER")
        return cls(cache_folder=Path(folder))
```

- Call `Settings.from_environment()` once at startup. Check that the folder can be prepared for its intended use before work starts. Pass the settings or the resolved path to callers.
- Compute the default only when the variable is absent. Reject invalid overrides. Log which source supplied the setting without exposing confidential values.

[Configuration](https://12factor.net/config)

## Moving or replacing a service or check

You need this section if you rebuild a service that others use, or move an automatic check to a new place.

### 52. Preserve compatibility where existing consumers depend on it

A feature branch may already have users. A merge to the main branch is a reason to check for dependencies, even if you cannot confirm a production release.

- Check release history, published promises, callers and actual usage. Simplify an unreleased implementation freely when nobody depends on it and no contract promises its behaviour.
- Preserve the operations, data formats and behaviour that clients rely on. Coordinate breaking changes and migrations with affected consumers, including other developers using an unreleased service.
- Distinguish data the service owns from results its clients calculate. If source is unavailable, compare real requests and responses with the running service’s API description. Mark inferred behaviour as unconfirmed.
- Ask the service owners about gaps or conflicting evidence, especially for simultaneous updates and operations that can delete data. Test the behaviour clients depend on before switching over.

[Backwards compatibility](https://google.aip.dev/180) · [OpenAPI Specification](https://spec.openapis.org/oas/v3.1.1.html)

### 53. Put a check that only some projects need in a plugin, and prove it still works

Other projects then do not have to run it or work around it. After the move, a check that quietly catches less looks the same as code with no problems.

- Register the plugin and keep its project-specific logic out of the program that runs the checks. Run it only in repositories whose settings turn it on.
- Make every check use the same exit codes, such as 0 for passed and 1 for problems found.
- When moving an existing check, enable the plugin, run both versions on the same input and compare all results. They must agree.

[Creating and discovering plugins](https://packaging.python.org/en/latest/guides/creating-and-discovering-plugins/) · [pluggy](https://pluggy.readthedocs.io/en/stable/)

## API definition, documentation and verification

### 37. Maintain one authoritative definition of each published API

An application programming interface (API) tells callers which operations they can use and what each accepts and returns. If a release makes an argument optional but the editor still marks it as required, callers get conflicting advice.

- Choose one definition per release. For ordinary Python, use the typed public code. For a compiled application or an interface shared across languages, a versioned, machine-readable description can serve the same purpose.
- For each published data format, define the fields and constraints once per version in executable code or a machine-readable schema. Generate the field reference from that definition or check it against the implementation. Use the README for a worked example and the decisions a caller needs to make.
- Record public names, parameter types and calling rules, return types, enumeration values, deprecations and documentation. Generate the reference and any type stubs from the same definition. A stub gives editors and type checkers the signature without the implementation, for example `def send_invoice(*, copy_to: str | None = None) -> None: ...`.
- Make the release description available offline. Check it against the shipped implementation, including compiled modules. Fix errors in the authoritative definition and regenerate the outputs.

[Distributing type information](https://peps.python.org/pep-0561/) · [Writing type stubs](https://typing.python.org/en/latest/guides/writing_stubs.html)

### 54. Automatically generate a compact, versioned API index for AI agents

An agent looking up one function should be able to find it without loading the entire manual.

- Build the index alongside the reference from the authoritative API definition in [Task-specific 37](#37-maintain-one-authoritative-definition-of-each-published-api). Publish it with the matching release. Markdown is suitable for the generated output.
- Give each public entry its name, a brief purpose and a link to its detailed reference. Keep signatures, supported keywords, related calls and worked examples on the linked pages.
- Start with the index and open the relevant pages. Check every link against the published version.

[Sphinx automatic summaries](https://www.sphinx-doc.org/en/master/usage/extensions/autosummary.html)

### 55. Generate API documentation deterministically and validate it automatically

A generator can reproduce the same mistake every time. Check the reference against the implementation as well as checking that the build is repeatable.

- Build twice in clean folders with the same inputs and tool versions. Compare the outputs. Use stable ordering and keep changing timestamps out of the generated content.
- In continuous integration, compare documented names and signatures with the released interface. Flag missing, obsolete or stale entries. Regenerate any checked-in reference and fail if it differs.
- Check links and run examples in a safe test environment. For published inputs, pass the actual documented example through the reader. For outputs, check a real result against the documented format. Use behaviour tests for claims a signature cannot prove, such as what a call returns for an empty result.
- Label inferred or unverified behaviour explicitly. Record the uncertainty where it exists.

[Testing examples](https://docs.python.org/3/library/doctest.html) · [Checking stubs against the implementation](https://mypy.readthedocs.io/en/stable/stubtest.html)

## Narrow Python cases

You need this section only when you write the kind of code that a title names.

### 58. When each item should be visited once, mark it before following its links

If two pages link to each other, code that does not remember where it has been goes round forever. When each item should be visited once, skip items already in the visited set. Add an item before following its links.

```python
def iter_pages(start: str, links: Mapping[str, Sequence[str]]) -> Iterator[str]:
    visited: set[str] = set()
    stack = [start]
    while stack:
        page = stack.pop()
        if page in visited:
            continue
        visited.add(page)
        yield page
        stack.extend(reversed(links[page]))
```

- A stack returns the last item you added first. Add the children in reverse to visit them in their normal order.
- You may use a stack instead of a function that calls itself when the links go deep, because Python limits how deeply calls can nest.

[networkx.algorithms.traversal.depth\_first\_search](https://networkx.org/documentation/stable/_modules/networkx/algorithms/traversal/depth_first_search.html) · [5. Data Structures](https://docs.python.org/3/tutorial/datastructures.html)

### 59. Compare unpacked contents when saving changes a file’s layout or timestamps

Some formats write a new timestamp or reorder their entries on each save. A hash of the whole file then differs although the contents are the same. Compare the unpacked entries instead.

```python
# Good: compares the stored files, not the zip files themselves
with ZipFile(first_zip) as first, ZipFile(second_zip) as second:
    assert sorted(first.namelist()) == sorted(second.namelist())
    for name in first.namelist():
        assert first.read(name) == second.read(name)
```

- If the data must be preserved exactly, read the original and restored data directly and compare their bytes.
- Before you test a restore, check that you can write to the target. If it is read-only, stop with an error, because the test would say nothing about your restore code. Let any restore error fail the test.

[Unit Testing](https://abseil.io/resources/swe-book/html/ch12.html)
