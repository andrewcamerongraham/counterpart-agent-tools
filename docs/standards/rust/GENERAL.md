<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->
# Rust · General standards

[Shared standards](../README.md)

Read these rules alongside the [engineering standards](../engineering/GENERAL.md). The R numbers identify Rust rules. Examples use Rust 2024 and omit surrounding code. Assertions and calls to unwrap in examples run in tests. The library examples use a fictional package called `queue_tools`.

## Names and borrowing

### R1. Use Rust spelling for public names

Use `UpperCamelCase` for types, `snake_case` for functions and modules, and `SCREAMING_SNAKE_CASE` for constants. Treat an acronym as a word. Keep a required external spelling at the boundary.

```rust
pub struct HttpClient;
pub const MAX_RETRIES: u8 = 3;
pub fn build_client() -> HttpClient {
    HttpClient
}
```

A reader who knows the type is HttpClient can predict how to spell it when searching the documentation.

[Rust API Guidelines · naming](https://rust-lang.github.io/api-guidelines/naming.html)

### R2. Name a conversion by what happens to the original

Use `as_` for a cheap borrowed view, `to_` for a conversion that can do work while leaving the original available, and `into_` when the caller gives up the original. Usually omit get_ on a simple field accessor.

```rust
pub struct Label(String);
impl Label {
    pub fn as_str(&self) -> &str { &self.0 }
    pub fn to_bytes(&self) -> Vec<u8> {
        self.0.as_bytes().to_vec()
    }
    pub fn into_string(self) -> String { self.0 }
}
```

The caller can tell which method copies the bytes and which hands over the existing string.

[Rust API Guidelines · naming](https://rust-lang.github.io/api-guidelines/naming.html)

### R3. Let callers choose how to iterate

For collections, offer `iter()` for borrowed items, `iter_mut()` for mutable ones and `IntoIterator` for the forms that support a for loop. Omit mutable access if edits could break a guarantee.

```rust
let mut ids = vec![1, 2];
for id in ids.iter_mut() { *id += 1; }
assert_eq!(ids.iter().sum::<i32>(), 5);
let owned: Vec<_> = ids.into_iter().collect();
assert_eq!(owned, [2, 3]);
```

A sorted collection could lose its ordering if callers could change any item in place.

[Rust API Guidelines · naming](https://rust-lang.github.io/api-guidelines/naming.html)

### R4. Borrow a value when you only need to read it

Use a reference such as `&str` or a slice when it covers the operation. Take ownership when you need to keep the value. Use `AsRef` when several input types need the same cheap view.

```rust
pub fn first_word(text: &str) -> Option<&str> {
    text.split_whitespace().next()
}
let title = String::from("Build report");
assert_eq!(first_word(&title), Some("Build"));
assert_eq!(title.len(), 12);
```

The result points into the original text. Neither side has to allocate another string.

[Rust documentation · trait.AsRef](https://doc.rust-lang.org/std/convert/trait.AsRef.html)

## Types and concurrency

### R5. Give easily confused values distinct types

Wrap values that must never be swapped in separate types. Keep fields private when callers must go through validation. A type alias alone cannot prevent a mix-up.

```rust
pub struct JobId(pub u64);
pub struct WorkerId(pub u64);
pub fn assign(job: JobId, worker: WorkerId) {
    println!("{} -> {}", job.0, worker.0);
}
assign(JobId(3), WorkerId(7));
```

Reversing the two arguments becomes a compile error, even though both identifiers contain numbers.

[Rust API Guidelines · type-safety](https://rust-lang.github.io/api-guidelines/type-safety.html)

### R6. Name each choice when a flag would be unclear

Use an enum for a closed set of alternatives. Match each case explicitly when a new choice needs a decision. Keep a boolean for a clear yes-or-no fact.

```rust
pub enum Conflict { Skip, Replace, Stop }
pub fn action(choice: Conflict) -> &'static str {
    match choice {
        Conflict::Skip => "skip file",
        Conflict::Replace => "replace file",
        Conflict::Stop => "stop import",
    }
}
```

Adding a fourth choice tells you exactly which matches still need to handle it.

[Rust API Guidelines · type-safety](https://rust-lang.github.io/api-guidelines/type-safety.html)

### R7. Implement the traits that make sense for the value

Derive standard operations such as comparison and hashing when field-by-field behaviour is correct. Provide useful `Debug` output without revealing secrets. Offer `Default` only when it gives a sensible usable value.

```rust
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct OrderId(pub u64);
```

An order ID works as a lookup key. Giving it a default of zero would invent an ID for a caller who forgot to supply one.

[Rust API Guidelines · interoperability](https://rust-lang.github.io/api-guidelines/interoperability.html)

### R8. Check promises about sharing values across threads

`Send` means ownership can move to another thread. `Sync` means multiple threads can safely share references. Let Rust infer these traits and test any guarantee your callers need. Keep thread-bound handles on their owning thread.

```rust
pub struct Queue(std::sync::Mutex<Vec<u64>>);
fn check_threads<T: Send + Sync>() {}
check_threads::<Queue>();
```

If a later edit makes Queue unsafe to share, this small compile-time test catches the change before callers upgrade.

[Rust documentation · trait.Sync](https://doc.rust-lang.org/std/marker/trait.Sync.html)

## Conversions and errors

### R9. Use a checked conversion when a value might not fit

Use `From` for an obvious, lossless conversion that always succeeds. Use `TryFrom` when conversion can fail. Give rounding or truncation a named operation when the caller wants it.

```rust
let wide = u32::from(300_u16);
assert!(u8::try_from(wide).is_err());
```

A cast to u8 would silently turn 300 into 44. A checked conversion gives the caller a chance to reject the input.

[Rust documentation · trait.From](https://doc.rust-lang.org/std/convert/trait.From.html)

### R10. Distinguish a missing value from an invalid one

Use `Option` when absence is expected. Use `Result` when an operation can fail. Combine them when both outcomes matter.

```rust
use std::num::ParseIntError;
fn read_limit(raw: Option<&str>)
    -> Result<Option<u32>, ParseIntError>
{
    raw.map(str::parse).transpose()
}
assert_eq!(read_limit(None), Ok(None));
assert_eq!(read_limit(Some("3")), Ok(Some(3)));
assert!(read_limit(Some("many")).is_err());
```

A missing setting can use the default. A typo in an explicit setting should reach the caller as an error.

[The Rust Programming Language · ch09-03-to-panic-or-not-to-panic](https://doc.rust-lang.org/book/ch09-03-to-panic-or-not-to-panic.html)

### R11. Keep the original cause when adding context

Use an existing error type if it tells the caller enough. When wrapping an error, explain the failed operation in `Display` and expose the underlying error through `Error::source()`.

```rust
use std::{error::Error, fmt, io};
#[derive(Debug)]
pub struct ReadConfig(pub io::Error);
impl fmt::Display for ReadConfig {
    fn fmt(&self, f: &mut fmt::Formatter<'_>)
        -> fmt::Result {
        f.write_str("could not read configuration")
    }
}
impl Error for ReadConfig {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        Some(&self.0)
    }
}
```

A diagnostic tool can show both the operation and the operating system error without printing the same cause twice.

[Rust documentation · trait.Error](https://doc.rust-lang.org/std/error/trait.Error.html)

### R12. Return recoverable failures to the caller

Propagate errors with ? or handle them explicitly. Avoid `unwrap()`, `expect()` and unchecked indexing on input that can be missing or malformed. Tests can assert that a known example succeeds.

```rust
fn read_count(text: &str)
    -> Result<u32, std::num::ParseIntError>
{
    text.trim().parse()
}
assert!(read_count("three").is_err());
```

One bad row in an import should leave the caller free to report the row and continue with the rest.

[The Rust Programming Language · ch09-03-to-panic-or-not-to-panic](https://doc.rust-lang.org/book/ch09-03-to-panic-or-not-to-panic.html)

## Construction and methods

### R13. Make construction easy to read at the call site

Use `Type::new` for straightforward construction. Name actions that acquire resources, such as open or connect. Group optional settings in a struct with named fields or use a builder when callers choose settings in steps.

```rust
use std::fs::OpenOptions;
let mut options = OpenOptions::new();
options.write(true).create_new(true);
// No file is created until options.open(path).
```

The reader can see which choices are enabled and when an operation can affect the filesystem.

[Rust documentation · struct.OpenOptions](https://doc.rust-lang.org/std/fs/struct.OpenOptions.html)

### R14. Return the result of a method directly

When an operation belongs to one value, make it a method. Return the answer as a value. Accept a mutable buffer when callers need to reuse storage or when changing that buffer is the purpose of the operation.

```rust
struct Line(String);
impl Line {
    fn words(&self) -> usize {
        self.0.split_whitespace().count()
    }
}
assert_eq!(Line("a b".into()).words(), 2);
```

A caller can use the count immediately without setting up an empty variable for the method to fill.

[Rust API Guidelines · predictability](https://rust-lang.github.io/api-guidelines/predictability.html)

### R15. Expose an intermediate result when callers can reuse it

Let callers keep an expensive or useful result between steps. Borrow from the input if the result can share its storage. Keep temporary details private when no caller needs them.

```rust
fn split_label(line: &str) -> Option<(&str, &str)> {
    line.split_once('=')
}
let (key, value) = split_label("size=42").unwrap();
assert_eq!(key, "size");
assert_eq!(value.parse::<u32>(), Ok(42));
```

The caller can validate the key and parse the value without searching the line twice or copying either part.

[Rust API Guidelines · flexibility](https://rust-lang.github.io/api-guidelines/flexibility.html)

### R16. Use Deref only when a wrapper can stand in for what it holds

`Deref` lets Rust look through one type to borrow another. Implement it only when that view is cheap, reliable and unsurprising. Use a named method when access needs a check. Avoid methods that hide methods on the inner value.

```rust
use std::ops::Deref;

fn greet(name: &str) -> String {
    format!("Hi, {name}")
}

let name = String::from("Sam");
let view: &str = name.deref();
assert_eq!(greet(view), "Hi, Sam");
assert_eq!(greet(&name), "Hi, Sam");
```

Rust can look through a wrapper automatically in many calls. That makes the choice part of your public interface. A wrapper that protects a password should never expose its text this way.

[The Rust Programming Language · ch15-02-deref](https://doc.rust-lang.org/book/ch15-02-deref.html)

### R17. Give operators their familiar meaning

Implement an operator only when readers can predict both the operation and the result type. Use a named method when several interpretations are plausible.

```rust
use std::time::Duration;
let wait = Duration::from_secs(2);
let retry = Duration::from_secs(3);
assert_eq!((wait + retry).as_secs(), 5);
```

Adding two durations gives another duration. Adding two dates has no equally clear meaning.

[Rust documentation · index](https://doc.rust-lang.org/std/ops/index.html)

### R18. Represent independent choices as a set

Use a set when several choices can apply at once. If a protocol packs them into bits, use named flags through an approved bitflags dependency or a small typed wrapper. Use an enum by itself for one exclusive choice.

```rust
use std::collections::HashSet;
#[derive(Eq, PartialEq, Hash)]
enum Access { Read, Write }
let allowed = HashSet::from([Access::Read, Access::Write]);
assert!(allowed.contains(&Access::Read));
```

Read and write can both be allowed. A set handles the combination without a separate variant for every possible mix.

[Project documentation · bitflags](https://docs.rs/bitflags/latest/bitflags/)

## Traits and visibility

### R19. Ask for Clone only when making a copy

Put a requirement on the operation that needs it. Apply it to the whole type only when the type itself needs that capability.

```rust
struct Entry<T>(T);

fn duplicate<T: Clone>(entry: &Entry<T>) -> T {
    entry.0.clone()
}

let number = Entry(7);
assert_eq!(duplicate(&number), 7);

struct Ticket;
let _ticket = Entry(Ticket);
```

Storing a ticket needs no copying. Requiring every stored value to support copying would reject a valid ticket before anyone tried to copy it.

[The Rust Programming Language · ch10-02-traits](https://doc.rust-lang.org/book/ch10-02-traits.html)

### R20. Use one interface when different types must work together

If callers need to store several kinds of value together, test them in one collection using a shared trait. Keep the methods they call usable through that trait.

```rust
trait Label {
    fn text(&self) -> &str;
}

struct Job;
struct Worker;

impl Label for Job {
    fn text(&self) -> &str { "Build" }
}
impl Label for Worker {
    fn text(&self) -> &str { "Sam" }
}

let items: [&dyn Label; 2] = [&Job, &Worker];
assert_eq!(items[0].text(), "Build");
assert_eq!(items[1].text(), "Sam");
```

One list can display jobs and workers without checking the kind of each item. Keeping this example as a test catches changes that would make the shared interface unusable.

[The Rust Programming Language · ch18-02-trait-objects](https://doc.rust-lang.org/book/ch18-02-trait-objects.html)

### R21. Decide whether other packages can add implementations

Leave a public trait open when callers should extend it. If the library must control every implementation, document that restriction and enforce it with a private prerequisite. Rust calls this sealing a trait.

```rust
pub mod formats {
    mod private {
        pub trait Sealed {}
    }

    /// Only this library can add formats.
    pub trait Format: private::Sealed {}
    pub struct Json;
    impl private::Sealed for Json {}
    impl Format for Json {}
}

fn export(_: &impl formats::Format) {}
export(&formats::Json);
```

Suppose a library supports only formats its own decoder understands. Callers can use the supported formats, but they cannot claim that the decoder supports another one. If users should add their own decoders, leave the trait open.

[Rust API Guidelines · future-proofing](https://rust-lang.github.io/api-guidelines/future-proofing.html)

### R22. Expose the operation callers need and keep storage private

Make a method public when callers need that operation. Keep its storage private unless you intend to support direct access. Use `pub(crate)` for helpers shared only within the library.

```rust
pub mod catalog {
    pub struct Catalog {
        names: Vec<String>,
    }

    impl Catalog {
        pub fn new(names: Vec<String>) -> Self {
            Self { names }
        }

        pub fn contains(&self, name: &str) -> bool {
            self.names.iter().any(|item| item == name)
        }
    }
}

let books = catalog::Catalog::new(vec!["Dune".into()]);
assert!(books.contains("Dune"));
assert!(!books.contains("Emma"));
```

Callers can ask whether a book exists. You can later replace the list with a faster set without changing those calls. Promising a specific storage type to callers would make that change harder.

[The Rust Programming Language · ch07-03-paths-for-referring-to-an-item-in-the-module-tree](https://doc.rust-lang.org/book/ch07-03-paths-for-referring-to-an-item-in-the-module-tree.html)

## Streams and resources

### R23. Accept standard readers and writers for stream operations

Use `Read` or `Write` when the operation only needs a byte stream. A generic parameter taken by value lets a caller pass either an owned stream or a mutable reference to one. Request extra capabilities such as seeking only when needed.

```rust
use std::io::{self, Write};
fn write_header(mut out: impl Write) -> io::Result<()> {
    out.write_all(b"ID\n")
}
let mut bytes = Vec::new();
write_header(&mut bytes).unwrap();
assert_eq!(bytes, b"ID\n");
```

The same function can write to a file or to an in-memory test buffer. Passing a reference keeps the buffer available for inspection.

[Rust documentation · trait.Write](https://doc.rust-lang.org/std/io/trait.Write.html)

### R24. Report cleanup failures while the caller can still act

Use automatic cleanup through `Drop` for routine release. Keep it safe during error handling and avoid panics. Offer an explicit finish or close operation if cleanup can block or fail. Check the result before reporting success.

```rust
use std::io::{self, BufWriter, Write};
fn save(out: impl Write) -> io::Result<()> {
    let mut writer = BufWriter::new(out);
    writer.write_all(b"complete")?;
    writer.flush()
}
assert!(save(Vec::new()).is_ok());
```

A buffered write can appear to succeed before the destination sees any bytes. An explicit flush can report a late failure. It does not guarantee that data has reached durable storage.

[Rust documentation · struct.BufWriter](https://doc.rust-lang.org/std/io/struct.BufWriter.html)

## Validation and collections

### R25. Reject invalid input before creating a value

Use a checked constructor or `TryFrom` when a value has restrictions. Keep its fields private so callers cannot skip the check. Report invalid input as an error.

```rust
use std::num::NonZeroU16;

fn worker_count(n: u16) -> Result<NonZeroU16, &'static str> {
    NonZeroU16::new(n).ok_or("choose at least one worker")
}

assert!(worker_count(0).is_err());
assert_eq!(worker_count(3).unwrap().get(), 3);
```

Once the count has a type that excludes zero, the scheduler can use it without repeating the check.

[Rust documentation · trait.TryFrom](https://doc.rust-lang.org/std/convert/trait.TryFrom.html)

### R26. Warn when discarding a result would lose the work

Handle errors or pass them back to the caller. Use `#[must_use]` on a function or type when ignoring its value would probably be a mistake. `Result` already carries this warning. Explain any deliberate discard that could hide a failure.

```rust
#[must_use = "save the returned list of retry delays"]
fn retry_delays() -> [u32; 3] {
    [1, 2, 4]
}

let delays = retry_delays();
assert_eq!(delays[0], 1);
```

Calling retry_delays() alone schedules nothing. The compiler can point out that the caller threw away the only result.

[Rust documentation · diagnostics](https://doc.rust-lang.org/reference/attributes/diagnostics.html)

### R27. Build and extend collections through standard Rust operations

Use collect to build a collection and extend to add items to an existing one. For a custom collection, implement `FromIterator` and `Extend` when those operations make sense. Provide a checked alternative if adding an item can fail.

```rust
let mut ports: Vec<u16> = (8000..8002).collect();
ports.extend([9000, 9001]);
assert_eq!(ports, [8000, 8001, 9000, 9001]);
```

Callers can reuse existing storage or build a fresh collection using the same operations they already know.

[Rust documentation · trait.FromIterator](https://doc.rust-lang.org/std/iter/trait.FromIterator.html)

### R28. Use a short iterator chain for a simple transformation

Use iterator methods when they make the steps easy to follow. Keep a loop when it makes early exits, recovery or side effects clearer. Use the collection’s own lookup and update methods when they already do the job.

```rust
let names = [" Sam ", "   ", " Jo "];
let cleaned: Vec<_> = names.into_iter()
    .map(str::trim)
    .filter(|name| !name.is_empty())
    .collect();

assert_eq!(cleaned, ["Sam", "Jo"]);
```

The order matters. Trimming before filtering also removes a name made entirely of spaces.

[Rust documentation · index](https://doc.rust-lang.org/std/iter/index.html)

### R29. Ask directly whether a condition holds

Use a boolean directly. Use `is_empty` for an empty collection, contains for membership and a length comparison when the actual count matters.

```rust
fn can_start(ready: bool, jobs: &[u32]) -> bool {
    ready && !jobs.is_empty()
}

assert!(can_start(true, &[7]));
assert!(!can_start(true, &[]));
```

A reader sees both conditions immediately. Starting requires a ready worker and at least one job.

[Rust documentation · primitive.slice](https://doc.rust-lang.org/std/primitive.slice.html)

## State, imports and output

### R30. Give mutable state a clear owner

Keep changing state on the object or run that owns it. Pass it to the operations that need it. Avoid mutable globals. If threads really need to update the same state, coordinate access with a lock, an atomic operation or a single owner that receives messages.

```rust
#[derive(Default)]
struct Run {
    completed: usize,
}

let mut first = Run::default();
let second = Run::default();
first.completed += 1;

assert_eq!(first.completed, 1);
assert_eq!(second.completed, 0);
```

One run cannot accidentally change the next run’s progress. A lock around one global counter would still mix their totals.

[Rust documentation · static-mut-references](https://doc.rust-lang.org/edition-guide/rust-2024/static-mut-references.html)

### R31. Cache a value once only while its inputs stay fixed

When repeated work is expensive, use `OnceCell` for a value local to one thread or `OnceLock` when threads share it. Keep the cache with its inputs. If those inputs change, rebuild the cache or use a key that distinguishes them.

```rust
use std::cell::OnceCell;
let text = "one two three";
let words = OnceCell::new();
let count = || words.get_or_init(|| text.split_whitespace().count());

assert_eq!(*count(), 3);
assert_eq!(*count(), 3);
```

The first call computes the count. The second reads it. Sharing that cell across different documents would return the first document’s count for every document.

[Rust documentation · struct.OnceLock](https://doc.rust-lang.org/std/sync/struct.OnceLock.html)

### R32. Import the names you use

List imported names explicitly in production modules. Group related names under one path. A wildcard import can be reasonable in a small test module that exercises its parent or for a library’s documented prelude.

```rust
use std::collections::{HashMap, HashSet};

let ports = HashSet::from([80, 443]);
let services = HashMap::from([(443, "https")]);
assert!(ports.contains(&443));
assert_eq!(services.get(&443), Some(&"https"));
```

Readers can trace each name to its source. A dependency adding a new name is less likely to cause a conflict.

[The Rust Programming Language · ch07-04-bringing-paths-into-scope-with-the-use-keyword](https://doc.rust-lang.org/book/ch07-04-bringing-paths-into-scope-with-the-use-keyword.html)

### R33. Use Rust’s formatting conventions for numbers

Use standard format codes for numeric output. When a custom type represents a number, implement the relevant formatting traits, such as `LowerHex` for lowercase hexadecimal. Use named values directly in the format string when that is clearer.

```rust
let byte = 42_u8;
assert_eq!(format!("{byte:02x}"), "2a");
assert_eq!(format!("{byte:08b}"), "00101010");
```

The same number can be presented in different bases and widths without a separate conversion function for each display.

[Rust documentation · index](https://doc.rust-lang.org/std/fmt/index.html)

### R34. Keep program output separate from diagnostics

To [keep command results separate from diagnostics](../engineering/GENERAL.md#keep-command-results-separate-from-diagnostics), accept an `impl Write` destination for formatted results. The command can pass `std::io::stdout().lock()` and use `eprintln!` for a user-facing error. Use the project’s logging interface for operational events.

```rust
use std::io::{self, Write};

fn report_count(mut output: impl Write, count: u32)
    -> io::Result<()>
{
    writeln!(output, "{count}")
}

let mut output = Vec::new();
report_count(&mut output, 42).unwrap();
assert_eq!(output, b"42\n");
```

Another program can read the count as a number. A progress message on the same stream would break that caller.

[The Rust Book · Redirecting errors](https://doc.rust-lang.org/book/ch12-06-writing-to-stderr-instead-of-stdout.html) · [Project documentation · log](https://docs.rs/log/latest/log/)

## Library features and macros

### R35. Name optional features after what they add

Give related features consistent names. Prefer features that add capabilities and can be enabled together. Use an existing dependency’s name when the feature adds support for it. Test the library with and without the feature.

```toml
[features]
serde = ["dep:serde"]

[dependencies]
serde = { version = "1", optional = true, features = ["derive"] }
```

Cargo can combine features requested by different callers. Enabling support for saving data should leave existing behaviour intact.

[Rust documentation · features](https://doc.rust-lang.org/cargo/reference/features.html)

### R36. Make serialization a deliberate part of the interface

Use Serde when callers need to save or exchange Rust values. Derive only the directions you support. Keep internal details out of the saved format. Check that reading a value enforces the same restrictions as creating it.

```rust
#[cfg_attr(feature = "serde",
    derive(serde::Serialize, serde::Deserialize))]
pub struct Settings {
    pub workers: std::num::NonZeroU16,
}
```

Here the optional feature adds reading and writing. Even a hand-edited file cannot set the worker count to zero because the field type rejects it.

[Project documentation · derive](https://serde.rs/derive.html)

### R37. Make a macro read like the Rust it generates

Prefer a function when it can do the job. When a macro generates an item, accept ordinary Rust syntax for its type, visibility and attributes. Test it where callers will use it, including compound types.

```rust
macro_rules! record {
    ($(#[$attr:meta])* $vis:vis struct $name:ident($access:vis $field:ty);) => {
        $(#[$attr])*
        $vis struct $name($access $field);
    };
}

record! {
    #[derive(Debug)]
    pub struct Batch(pub Vec<u64>);
}
```

A caller can use `Vec<u64>` as the field type and choose whether the record is public. The macro preserves the requested `Debug` support.

[Rust API Guidelines · macros](https://rust-lang.github.io/api-guidelines/macros.html)

## Documentation and safety

### R38. Start the library documentation with a useful first call

Explain what the library does at its entry point. Document each public item where it is defined. Link related items with Rust documentation links and check them during the build. Link external claims to their sources.

````rust
//! Choose a worker count for a job queue.
//!
//! Use [`workers`] to reject a queue with no workers.
//!
//! ```
//! assert_eq!(queue_tools::workers(2)?.get(), 2);
//! # Ok::<(), &'static str>(())
//! ```
````

A new caller can find a starting point and follow the link to the details. Rustdoc can flag a broken link after a rename.

[Rust documentation · what-to-include](https://doc.rust-lang.org/rustdoc/write-documentation/what-to-include.html)

### R39. Run the examples that teach callers how to use the library

Write examples as documentation tests. Show typical calls and important edge cases. Use `?` to pass on unexpected errors. Share an example across closely related items when it already demonstrates them. Use `no_run` when a real call requires an outside service.

````rust
/// Validates a queue’s worker count.
///
/// ```
/// let limit = queue_tools::workers(3)?;
/// assert_eq!(limit.get(), 3);
/// # Ok::<(), &'static str>(())
/// ```
````

Rustdoc runs this example as a caller would. The hidden final line lets the example use ? while keeping the rendered instructions short.

[Rust documentation · documentation-tests](https://doc.rust-lang.org/rustdoc/write-documentation/documentation-tests.html)

### R40. Tell callers how a function can fail

Document a failure condition only when it communicates a public guarantee or caller obligation that the interface leaves unclear. Prefer types and executable tests. Avoid prose that repeats the implementation. Use `Errors`, `Panics` and `Safety` where they apply. Always state the safety obligations of unsafe interfaces.

````rust
use std::num::NonZeroU16;

/// Validates a queue’s worker count.
///
/// ```
/// assert!(queue_tools::workers(0).is_err());
/// assert_eq!(queue_tools::workers(1)?.get(), 1);
/// # Ok::<(), &'static str>(())
/// ```
pub fn workers(count: u16) -> Result<NonZeroU16, &'static str> {
    NonZeroU16::new(count).ok_or("choose at least one worker")
}
````

The return type guarantees a nonzero count. The example shows callers whether zero is rejected or replaced with a default.

[Rust API Guidelines · documentation](https://rust-lang.github.io/api-guidelines/documentation.html)

### R41. Explain why each unsafe operation is valid

Prefer safe Rust. Where unsafe code is necessary and permitted, keep it small. Document the caller’s obligations and explain beside each unsafe block or implementation how the code meets them. A lint exception has a different purpose and needs its own reason.

```rust
/// Reads a count supplied by a native caller.
///
/// # Safety
/// The pointer must be aligned and valid for reading
/// an initialized u16 without concurrent writes.
pub unsafe fn read_count(ptr: *const u16) -> u16 {
    // SAFETY: The caller guarantees a valid, aligned read
    // and no concurrent writes. We read once, immediately.
    unsafe { ptr.read() }
}
```

The compiler cannot check the pointer supplied by another language. A reviewer needs the precise promise to verify at each call site.

[Rust documentation · keyword.unsafe](https://doc.rust-lang.org/stable/std/keyword.unsafe.html)

## Packaging, releases and checks

### R42. Declare the supported Rust version and package metadata

Record the edition and oldest supported compiler separately in `Cargo.toml`. Test the minimum version you advertise. For published packages, include an accurate description, repository and project-approved license. Inherit shared values from the workspace where appropriate.

```toml
[package]
name = "queue_tools"
version = "2.0.0"
edition = "2024"
rust-version = "1.85"
description = "Validate worker counts for job queues"
license = "MPL-2.0"
publish = false
```

The edition selects language rules. The compiler version tells users what toolchain they need. This private example illustrates the fields and sets no project-wide minimum.

[Rust documentation · manifest](https://doc.rust-lang.org/cargo/reference/manifest.html)

### R43. Explain release changes from the caller’s point of view

Check changes to public types, behaviour, features and dependencies for compatibility. Choose the version accordingly. In the release notes, explain who is affected and how to migrate. Keep private implementation details out of the public contract.

```text
2.0.0 — Worker counts

workers(0) now returns an error.
Previously, zero selected one worker.
Pass 1 explicitly to keep the old behaviour.
```

The signature can stay the same while an existing caller loses behaviour it relies on. The example assumes that the old behaviour was documented.

[Rust documentation · semver](https://doc.rust-lang.org/cargo/reference/semver.html)

### R44. Fix correctness problems and investigate suspicious code

Fix correctness findings from Clippy, Rust’s code checker. Check suspicious findings against the intended behaviour. For a justified exception allowed by the project, limit it to the affected code and give the reason. Prefer `#[expect]` when a stale exception should trigger a warning. Keep correctness and safety checks in force.

```rust
// Comparing a value with itself would miss every update.
fn changed(previous: u16, current: u16) -> bool {
    previous != current
}

assert!(changed(2, 3));
assert!(!changed(2, 2));
```

A check can catch a repeated operand. The two examples also show whether the comparison should mean changed or unchanged.

[Rust documentation · lints](https://doc.rust-lang.org/clippy/lints.html)

### R45. Apply shared Rust checks to each workspace member

Define shared checks once at the workspace root. Opt each member into that policy in its own manifest. Run checks across all members. Keep specific lint choices in configuration.

```toml
# Root manifest
[workspace.lints.rust]
unused_must_use = "deny"

# Each package manifest, including a root package
[lints]
workspace = true
```

A workspace is a group of Rust packages built together. Merely defining the checks at the root can leave a package unchecked.

[Rust documentation · workspaces](https://doc.rust-lang.org/cargo/reference/workspaces.html)

### R46. Let rustfmt handle layout

Use the project’s Rust formatter and check the complete workspace without rewriting files in continuous integration. Remove redundant parentheses when they add no clarity. Keep grouping that helps a reader understand an expression.

```sh
cargo fmt --all -- --check
```

A consistent layout keeps formatting decisions out of code review. A check reports differences without silently changing what was submitted.

[Project documentation · rustfmt](https://github.com/rust-lang/rustfmt)
