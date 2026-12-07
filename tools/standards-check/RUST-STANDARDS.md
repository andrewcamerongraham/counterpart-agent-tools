<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Rust standards

These are the shared Rust standards for the operator's repositories. A repository consumes them by release pin and copies the shipped lint and formatting settings.

## Quick reference

| Rule | In one line | Enforced by |
| --- | --- | --- |
| 1 | Casing conforms to RFC 430. | non_camel_case_types, non_snake_case, non_upper_case_globals, review, upper_case_acronyms |
| 2 | Name conversions and getters by their Rust conventions. | must_use_candidate, review, wrong_self_convention |
| 3 | Methods that build collections and iterators follow the collection conventions. | review |
| 4 | Implement `Copy` only for types that are safe to copy. | expl_impl_clone_on_copy, review |
| 5 | Make feature gates additive and off by default. | review |
| 6 | Public types eagerly implement the common traits. | missing_debug_implementations, review |
| 7 | Use the standard conversion and collection traits. | from_over_into, review |
| 8 | Implement serde traits when serialization is part of the API. | review |
| 9 | Make public types `Send` and `Sync` where possible. | review |
| 10 | Define a public error type with `Display`, `Error`, and `source`. | result_large_err, review |
| 11 | Use the standard formatting and I/O traits for numbers and streams. | review |
| 12 | Follow the macro conventions for syntax, attributes, placement, visibility, and fragments. | review |
| 13 | Document the crate and give it a landing page. | missing_crate_level_docs, missing_docs, review |
| 14 | Provide examples for public items. | review |
| 15 | Document errors, panics, and safety contracts. | missing_errors_doc, missing_panics_doc, missing_safety_doc, review |
| 16 | Use intra-doc links. | broken_intra_doc_links, review |
| 17 | Keep release notes and hide implementation details. | review |
| 18 | Smart pointers implement `Deref` and `AsRef`. | review |
| 19 | Use static inherent constructors and implement `Default` when sensible. | new_without_default, review |
| 20 | Make types and trait implementations behave as users expect. | review |
| 21 | Expose the minimum and let callers choose types. | review |
| 22 | Use newtypes to make values distinct. | review |
| 23 | Use `Option` and `Result` for absence and failure. | review |
| 24 | Avoid lossy `as` casts. | cast_possible_truncation, cast_possible_wrap, cast_sign_loss, review |
| 25 | Reject invalid values at construction. | review |
| 26 | Do not panic in non-test code. | allow-expect-in-tests, allow-unwrap-in-tests, expect_used, indexing_slicing, panic, review, unwrap_used |
| 27 | Use results and `#[must_use]` instead of ignoring them. | must_use_candidate, review, unused_must_use |
| 28 | Validate at the boundary and keep failures visible. | review |
| 29 | Implement `Debug` for public types. | missing_debug_implementations, review |
| 30 | Make errors printable and inspectable. | review |
| 31 | Keep a public type or enum extensible without breaking callers. | review |
| 32 | Make a growable public type non-exhaustive. | review |
| 33 | Declare the edition and minimum supported Rust version. | edition, review |
| 34 | Justify every `unsafe` block and lint suppression with an `#[expect]` reason. | allow_attributes, allow_attributes_without_reason, review, unsafe_code |
| 35 | Document every public item. | missing_docs, review |
| 36 | Resolve every correctness lint before merging. | eq_op, review |
| 37 | Review every suspicious lint finding. | mut_mut, review |
| 38 | Format Rust source with rustfmt. | max_width, newline_style, reorder_imports, review, rustfmt |
| 39 | Keep functions short and simple. | review, too-many-lines-threshold |
| 40 | Borrow inputs instead of cloning them. | needless_pass_by_value, ptr_arg, review |
| 41 | Expose only the API the crate promises. | review |
| 42 | Inherit the workspace lint table in every crate. | review, standards-check pins, standards-check shared-files, standards-check workspace-lints |
| 43 | Do not glob-import names. | review, wildcard_imports |
| 44 | Do not mutate module-level state. | review, static_mut_refs |
| 45 | Use iterator adapters and the container's own operations. | review |
| 46 | Cache a computed value with `OnceLock` or `OnceCell`. | review |
| 47 | Test truthiness directly. | bool_comparison, len_zero, review |
| 48 | Prefer generics and trait bounds to `dyn Any`. | review |
| 49 | Use an enum for a closed set. | review |
| 50 | Bundle related options in a struct or builder. | review |
| 51 | Do not leave commented-out code. | review |
| 52 | Format arguments inline and log through a facade. | review, uninlined_format_args |
| 53 | Release resources with `Drop` or an explicit close. | review |
| 54 | Mark a TODO with a GitHub issue URL. | review |
| 55 | Name type parameters by convention. | review |
| 56 | Match exhaustively without a wildcard that hides a variant. | review |
| 57 | Derive the standard traits before reaching for a crate. | review |
| 58 | Declare fields in the type definition. | review |
| 59 | Avoid runtime patching and other power features. | review |
| 60 | Use trait bounds instead of type names. | review |

## Naming

### Rule 1: Casing conforms to RFC 430.

**Rule.** Use the case form that RFC 430 assigns to each kind of name.

**Why.** A consistent name lets a caller predict an API without reading its source.

**Example.**

```rust
pub struct HttpClient;
pub struct HttpServer;
```

**Does not apply.** This rule does not apply to a private item that never appears in a public signature.

**Sources.** https://rust-lang.github.io/rfcs/0430-finalizing-naming-conventions.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 2: Name conversions and getters by their Rust conventions.

**Rule.** Name a borrowing conversion `as_`, an expensive conversion `to_`, and a consuming conversion `into_`.

**Why.** A consistent name lets a caller predict an API without reading its source.

**Example.**

```rust
impl Widget {
    fn as_bytes(&self) -> &[u8] { self.bytes }
    fn into_parts(self) -> Parts { self.parts }
}
```

**Does not apply.** This rule does not apply to a private item that never appears in a public signature.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 3: Methods that build collections and iterators follow the collection conventions.

**Rule.** Make a method that builds a collection behave like the standard collection methods it resembles.

**Why.** A consistent name lets a caller predict an API without reading its source.

**Example.**

```rust
fn names(items: &[Item]) -> Vec<String> {
    items.iter().map(Item::name).collect()
}
```

**Does not apply.** This rule does not apply to a private item that never appears in a public signature.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/std/iter/index.html

### Rule 4: Implement `Copy` only for types that are safe to copy.

**Rule.** Derive `Copy` only when a bitwise copy is the whole value and the type owns no resource.

**Why.** A consistent name lets a caller predict an API without reading its source.

**Example.**

```rust
#[derive(Clone, Copy)]
pub struct Point { pub x: i32, pub y: i32 }
```

**Does not apply.** This rule does not apply to a private item that never appears in a public signature.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/std/marker/trait.Copy.html

### Rule 5: Make feature gates additive and off by default.

**Rule.** Add a feature that only adds capability, and never make a feature on by default.

**Why.** A consistent name lets a caller predict an API without reading its source.

**Example.**

```rust
[features]
default = []
tls = ["dep:tls"]
```

**Does not apply.** This rule does not apply to a private item that never appears in a public signature.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/cargo/reference/features.html

## Interoperability

### Rule 6: Public types eagerly implement the common traits.

**Rule.** Implement `Debug`, `Clone`, `PartialEq`, `Eq`, `Hash`, `PartialOrd`, and `Ord` when the type supports them.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
#[derive(Debug, PartialEq, Eq, Hash)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/fmt/trait.Debug.html

### Rule 7: Use the standard conversion and collection traits.

**Rule.** Implement `From` rather than `Into`, and implement `FromIterator` and `Extend` for a collection.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
impl From<Wire> for Local {
    fn from(value: Wire) -> Self { Self(value.0) }
}
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/convert/trait.From.html

### Rule 8: Implement serde traits when serialization is part of the API.

**Rule.** Derive the serde traits only when serialization is part of the API that the crate promises. The serde crate is the standard choice because the standard library has no serialization traits.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
#[derive(serde::Serialize, serde::Deserialize)]
pub struct Record { pub id: u64 }
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://serde.rs/

### Rule 9: Make public types `Send` and `Sync` where possible.

**Rule.** Keep a public type `Send` and `Sync` unless a field genuinely prevents it.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
fn share(value: std::sync::Arc<Config>) -> impl Send + Sync { value }
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/marker/trait.Send.html

### Rule 10: Define a public error type with `Display`, `Error`, and `source`.

**Rule.** Define one public error type that implements `Display` and `Error` and exposes its cause through `source`. Define it with the standard library alone; use a crate such as `thiserror` only when its derive removes enough boilerplate to justify the dependency.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
impl std::error::Error for ParseError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        self.source.as_deref()
    }
}
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/error/trait.Error.html

### Rule 11: Use the standard formatting and I/O traits for numbers and streams.

**Rule.** Implement the standard formatting traits for a binary number, and use `Read` and `Write` for streams.

**Why.** The standard traits let generic code accept the type without a special case.

**Example.**

```rust
fn hex(value: u32) -> String {
    format!("{value:#x}")
}
```

**Does not apply.** This rule does not apply to a type that is not part of the public API.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/fmt/index.html

## Macros

### Rule 12: Follow the macro conventions for syntax, attributes, placement, visibility, and fragments.

**Rule.** Make macro input evoke its output, compose with attributes, work where items work, respect visibility, and accept flexible type fragments.

**Why.** A macro that follows the item conventions composes with tools and attributes.

**Example.**

```rust
macro_rules! pair {
    ($a:expr, $b:expr) => { ($a, $b) };
}
```

**Does not apply.** This rule does not apply to a private macro that is used in one module.

**Sources.** https://rust-lang.github.io/api-guidelines/macros.html; https://doc.rust-lang.org/reference/macros-by-example.html

## Documentation

### Rule 13: Document the crate and give it a landing page.

**Rule.** Document the crate in detail and give its root a landing page that explains its use.

**Why.** A caller can use and maintain an item only from what its documentation states.

**Example.**

```rust
#![doc = include_str!("../README.md")]
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

### Rule 14: Provide examples for public items.

**Rule.** Give a public item an example that shows its ordinary use.

**Why.** A caller can use and maintain an item only from what its documentation states.

**Example.**

```rust
/// Parses a number.
///
/// # Examples
///
/// ```
/// let value = parse("7")?;
/// ```
pub fn parse(text: &str) -> Result<i32, ParseError> {
    text.parse().map_err(Into::into)
}
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

### Rule 15: Document errors, panics, and safety contracts.

**Rule.** Document the error conditions, the panic conditions, and the safety contract of every public function that has them.

**Why.** A caller can use and maintain an item only from what its documentation states.

**Example.**

```rust
/// Parses a number.
///
/// # Errors
///
/// Returns [`ParseError`] when the text is not a number.
pub fn parse(text: &str) -> Result<i32, ParseError> {
    text.parse().map_err(Into::into)
}
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 16: Use intra-doc links.

**Rule.** Link a related item with an intra-doc link instead of repeating its path as plain text.

**Why.** A caller can use and maintain an item only from what its documentation states.

**Example.**

```rust
pub struct Parser;

/// The error from [`Parser`].
pub struct ParseError;
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/write-documentation/linking-to-items-within-documentation.html

### Rule 17: Keep release notes and hide implementation details.

**Rule.** Write release notes for each release and hide implementation detail from the public documentation.

**Why.** A caller can use and maintain an item only from what its documentation states.

**Example.**

```rust
#[doc(hidden)]
pub mod internal;
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

## Predictability

### Rule 18: Smart pointers implement `Deref` and `AsRef`.

**Rule.** Implement `Deref` and `AsRef` for a smart pointer so it behaves like the value it wraps.

**Why.** A type that behaves as its name and traits promise is safe to use without reading its source.

**Example.**

```rust
impl<T> std::ops::Deref for Handle<T> {
    type Target = T;
    fn deref(&self) -> &T { &self.value }
}
```

**Does not apply.** This rule does not apply to an internal helper type.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/ops/trait.Deref.html

### Rule 19: Use static inherent constructors and implement `Default` when sensible.

**Rule.** Make a constructor a static inherent method, and implement `Default` when the type has a sensible default.

**Why.** A type that behaves as its name and traits promise is safe to use without reading its source.

**Example.**

```rust
impl Default for Config {
    fn default() -> Self { Self::new() }
}
```

**Does not apply.** This rule does not apply to an internal helper type.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/default/trait.Default.html

### Rule 20: Make types and trait implementations behave as users expect.

**Rule.** Do not add hidden state, surprising side effects, or a trait implementation that contradicts the type's name.

**Why.** A type that behaves as its name and traits promise is safe to use without reading its source.

**Example.**

```rust
impl Config {
    pub fn new() -> Self { Self::default() }
}
```

**Does not apply.** This rule does not apply to an internal helper type.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/convert/trait.AsRef.html

## Flexibility

### Rule 21: Expose the minimum and let callers choose types.

**Rule.** Expose the smallest useful surface, and let a caller choose input and output types with generics.

**Why.** A narrow signature lets a caller supply a type and costs the crate nothing.

**Example.**

```rust
pub fn read<R: std::io::Read>(reader: R) -> std::io::Result<Vec<u8>> {
    let mut out = Vec::new();
    reader.read_to_end(&mut out)?;
    Ok(out)
}
```

**Does not apply.** This rule does not apply when the crate owns both sides of the call.

**Sources.** https://rust-lang.github.io/api-guidelines/flexibility.html; https://doc.rust-lang.org/book/ch10-00-generics.html

## Type safety

### Rule 22: Use newtypes to make values distinct.

**Rule.** Wrap a value in a newtype when it must not be confused with another value of the same primitive type.

**Why.** A type that cannot hold an invalid value removes a class of runtime checks.

**Example.**

```rust
pub struct Meters(pub f64);
pub struct Seconds(pub f64);
```

**Does not apply.** This rule does not apply to a value that never leaves one function.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/book/ch19-04-advanced-types.html

### Rule 23: Use `Option` and `Result` for absence and failure.

**Rule.** Use `Option` for a value that can be absent and `Result` for an operation that can fail.

**Why.** A type that cannot hold an invalid value removes a class of runtime checks.

**Example.**

```rust
fn first(items: &[u8]) -> Option<u8> {
    items.first().copied()
}
```

**Does not apply.** This rule does not apply to a value that never leaves one function.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/std/option/enum.Option.html

### Rule 24: Avoid lossy `as` casts.

**Rule.** Replace a lossy `as` cast with `TryFrom` or a checked conversion that reports a failure.

**Why.** A type that cannot hold an invalid value removes a class of runtime checks.

**Example.**

```rust
let value: u32 = u8::try_from(raw)?;
```

**Does not apply.** This rule does not apply to a value that never leaves one function.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/std/convert/trait.TryFrom.html

### Rule 25: Reject invalid values at construction.

**Rule.** Build a value only through a constructor or `TryFrom` that rejects invalid input.

**Why.** A type that cannot hold an invalid value removes a class of runtime checks.

**Example.**

```rust
impl TryFrom<i64> for Port {
    type Error = PortError;
    fn try_from(value: i64) -> Result<Self, Self::Error> {
        u16::try_from(value).map(Self).map_err(|_| PortError)
    }
}
```

**Does not apply.** This rule does not apply to a value that never leaves one function.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/std/convert/trait.TryFrom.html

## Dependability

### Rule 26: Do not panic in non-test code.

**Rule.** Report a recoverable failure with `Result` instead of `unwrap`, `expect`, `panic!`, `todo!`, or an unchecked index.

**Why.** A library that reports failure instead of aborting lets the caller decide.

**Example.**

```rust
fn index(items: &[u8], position: usize) -> Option<u8> {
    items.get(position).copied()
}
```

**Does not apply.** This rule does not apply to test code, which may panic.

**Sources.** https://rust-lang.github.io/api-guidelines/dependability.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 27: Use results and `#[must_use]` instead of ignoring them.

**Rule.** Mark a result `#[must_use]` and do not discard it without an explicit reason.

**Why.** A library that reports failure instead of aborting lets the caller decide.

**Example.**

```rust
#[must_use]
pub fn parse(text: &str) -> Result<i32, ParseError> {
    text.parse().map_err(Into::into)
}
```

**Does not apply.** This rule does not apply to test code, which may panic.

**Sources.** https://rust-lang.github.io/api-guidelines/dependability.html; https://doc.rust-lang.org/reference/attributes/diagnostics.html

### Rule 28: Validate at the boundary and keep failures visible.

**Rule.** Validate input at the boundary and return a visible failure instead of a success-shaped empty value.

**Why.** A library that reports failure instead of aborting lets the caller decide.

**Example.**

```rust
fn load(path: &std::path::Path) -> Result<Config, ConfigError> {
    let text = std::fs::read_to_string(path).map_err(ConfigError::io)?;
    parse(&text)
}
```

**Does not apply.** This rule does not apply to test code, which may panic.

**Sources.** https://rust-lang.github.io/api-guidelines/dependability.html; https://doc.rust-lang.org/std/result/enum.Result.html

## Debuggability

### Rule 29: Implement `Debug` for public types.

**Rule.** Implement `Debug` for every public type so a log or a test failure can show it.

**Why.** A printable type can be diagnosed in a log or a test failure.

**Example.**

```rust
#[derive(Debug)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply to a type that is never shown to a user.

**Sources.** https://rust-lang.github.io/api-guidelines/debuggability.html; https://doc.rust-lang.org/std/fmt/trait.Debug.html

### Rule 30: Make errors printable and inspectable.

**Rule.** Implement `Display` and `Error` for an error type so a reader can print it and inspect its cause.

**Why.** A printable type can be diagnosed in a log or a test failure.

**Example.**

```rust
impl std::fmt::Display for ParseError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("invalid number")
    }
}
```

**Does not apply.** This rule does not apply to a type that is never shown to a user.

**Sources.** https://rust-lang.github.io/api-guidelines/debuggability.html; https://doc.rust-lang.org/std/error/trait.Error.html

## Future proofing

### Rule 31: Keep a public type or enum extensible without breaking callers.

**Rule.** Hide the fields of a growable public type behind a constructor and accessors, and seal a trait that callers must not implement.

**Why.** A public API that can grow without a breaking change survives a minor release.

**Example.**

```rust
pub struct Config {
    retries: u32,
}

impl Config {
    pub fn new() -> Self { Self { retries: 3 } }
    pub fn retries(&self) -> u32 { self.retries }
}
```

**Does not apply.** This rule does not apply to a type that the crate never exposes.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/attributes/type_system.html

### Rule 32: Make a growable public type non-exhaustive.

**Rule.** Mark a public enum or struct `#[non_exhaustive]` when a later release may add a variant or a field.

**Why.** A public API that can grow without a breaking change survives a minor release.

**Example.**

```rust
#[non_exhaustive]
pub enum Event { Started, Stopped }
```

**Does not apply.** This rule does not apply to a type that the crate never exposes.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/attributes/type_system.html

### Rule 33: Declare the edition and minimum supported Rust version.

**Rule.** Declare the edition and the minimum supported Rust version in the manifest, and keep them current.

**Why.** A public API that can grow without a breaking change survives a minor release.

**Example.**

```rust
[package]
edition = "2021"
rust-version = "1.81"
```

**Does not apply.** This rule does not apply to a type that the crate never exposes.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/cargo/reference/manifest.html

## Necessities

### Rule 34: Justify every `unsafe` block and lint suppression with an `#[expect]` reason.

**Rule.** Justify `unsafe` code and any lint suppression with the `reason` of an `#[expect]` attribute, and never suppress a correctness or safety finding. A `pub` `unsafe fn` documents its contract in a `# Safety` section of its `///` doc comment; any other `unsafe` item states the contract in the `reason`.

**Why.** A reader must be able to trust and use every public item.

**Example.**

```rust
#[expect(unsafe_code, reason = "calls the platform allocator")]
unsafe { platform_alloc() };
```

**Does not apply.** This rule does not apply to generated code that carries its own documentation.

**Sources.** https://rust-lang.github.io/api-guidelines/necessities.html; https://doc.rust-lang.org/reference/attributes/diagnostics.html

### Rule 35: Document every public item.

**Rule.** Write a doc comment for every public item that states its contract.

**Why.** A reader must be able to trust and use every public item.

**Example.**

```rust
pub fn len(&self) -> usize {
    self.bytes.len()
}
```

**Does not apply.** This rule does not apply to generated code that carries its own documentation.

**Sources.** https://rust-lang.github.io/api-guidelines/necessities.html; https://doc.rust-lang.org/rustdoc/

## Lint groups

### Rule 36: Resolve every correctness lint before merging.

**Rule.** Fix a finding from the clippy correctness group instead of suppressing it.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn compare(left: i32, right: i32) -> bool {
    left == right
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 37: Review every suspicious lint finding.

**Rule.** Read a finding from the clippy suspicious group and change the code or record why it is intended.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
let total = left.checked_add(right);
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 38: Format Rust source with rustfmt.

**Rule.** Let rustfmt own layout, line width, line endings, and import order.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn answer() -> i32 {
    42
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/rustfmt/; https://github.com/rust-lang/rustfmt/blob/master/Configurations.md

### Rule 39: Keep functions short and simple.

**Rule.** Keep a function short and shallow, name the parts of a complex condition, and return early or use `?` instead of nesting.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn depth(node: &Node) -> usize {
    match node {
        Node::Leaf => 1,
        Node::Branch(left, right) => 1 + depth(left).max(depth(right)),
    }
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 40: Borrow inputs instead of cloning them.

**Rule.** Take `&str`, `&[T]`, or another borrowed input when the function does not consume it, and avoid a needless clone.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn first(items: &[Item]) -> Option<&Item> {
    items.first()
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/flexibility.html

### Rule 41: Expose only the API the crate promises.

**Rule.** Keep an item private or `pub(crate)` until the crate promises it as public API.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
pub(crate) fn helper() {}
pub fn run() { helper() }
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/reference/visibility-and-privacy.html; https://rust-lang.github.io/api-guidelines/

### Rule 42: Inherit the workspace lint table in every crate.

**Rule.** Pin the shared release, copy its workspace lint table into the root manifest, and set `lints.workspace = true` in every crate.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn inherited_lints_are_on() -> bool {
    true
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/cargo/reference/workspaces.html; https://doc.rust-lang.org/cargo/reference/manifest.html

### Rule 43: Do not glob-import names.

**Rule.** Import each name explicitly instead of with a glob.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
use crate::config::Config;
use std::io::Read;
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/reference/items/use-declarations.html

### Rule 44: Do not mutate module-level state.

**Rule.** Avoid `static mut` and interior-mutable statics; use a synchronization primitive when shared state is required.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
static CONFIG: std::sync::OnceLock<Config> = std::sync::OnceLock::new();
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/reference/items/static-items.html; https://doc.rust-lang.org/std/sync/struct.OnceLock.html

### Rule 45: Use iterator adapters and the container's own operations.

**Rule.** Use an iterator adapter for a simple transform and the container's own method for a lookup or update.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
let names: Vec<String> = items.iter().map(Item::name).collect();
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/std/iter/index.html; https://rust-lang.github.io/api-guidelines/

### Rule 46: Cache a computed value with `OnceLock` or `OnceCell`.

**Rule.** Compute a fixed value once with `OnceLock` or `OnceCell` instead of recomputing it on each access.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
static LIMIT: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/std/sync/struct.OnceLock.html; https://doc.rust-lang.org/std/cell/struct.OnceCell.html

### Rule 47: Test truthiness directly.

**Rule.** Test a boolean directly and test emptiness with `is_empty` rather than a comparison.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
if items.is_empty() {
    return;
}
if flag {
    return;
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 48: Prefer generics and trait bounds to `dyn Any`.

**Rule.** State the operations the code needs as a trait bound instead of erasing the type to `dyn Any`.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn first<T>(items: &[T]) -> Option<&T> {
    items.first()
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch10-02-traits.html; https://doc.rust-lang.org/std/any/index.html

### Rule 49: Use an enum for a closed set.

**Rule.** Model a closed set of cases as an enum so the compiler rejects an unknown case.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
pub enum Shape {
    Circle(f64),
    Square(f64),
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch06-00-enums.html; https://rust-lang.github.io/api-guidelines/type-safety.html

### Rule 50: Bundle related options in a struct or builder.

**Rule.** Bundle related options in a struct with named typed fields, or in a builder, instead of a map or a long parameter list.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
pub struct Options {
    pub retries: u32,
    pub timeout: std::time::Duration,
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch05-00-structs.html; https://rust-lang.github.io/api-guidelines/

### Rule 51: Do not leave commented-out code.

**Rule.** Delete commented-out code and keep only a note that a reader needs.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn run() -> i32 {
    1
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 52: Format arguments inline and log through a facade.

**Rule.** Put format arguments inline, and log through a logging facade instead of `println!`. The `log` crate is the facade that lets the binary choose the backend.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
log::info!("loaded {count} records");
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://docs.rs/log/latest/log/

### Rule 53: Release resources with `Drop` or an explicit close.

**Rule.** Release a resource with `Drop`, and add an explicit close when closing can fail or block.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
impl Drop for FileHandle {
    fn drop(&mut self) {
        let _ = self.file.flush();
    }
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/std/ops/trait.Drop.html; https://rust-lang.github.io/api-guidelines/

### Rule 54: Mark a TODO with a GitHub issue URL.

**Rule.** Write a TODO comment that holds a GitHub issue URL, so the work has an owner.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
// TODO: https://github.com/example/project/issues/12
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/

### Rule 55: Name type parameters by convention.

**Rule.** Name a type parameter by its role, such as `T` for a value, `K` and `V` for a map, or a descriptive name.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn first<T>(items: &[T]) -> Option<&T> {
    items.first()
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch10-00-generics.html; https://rust-lang.github.io/api-guidelines/naming.html

### Rule 56: Match exhaustively without a wildcard that hides a variant.

**Rule.** Match every variant explicitly and avoid a wildcard arm that would hide a new variant.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
match event {
    Event::Started => start(),
    Event::Stopped => stop(),
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch06-02-match.html; https://rust-lang.github.io/api-guidelines/

### Rule 57: Derive the standard traits before reaching for a crate.

**Rule.** Derive the standard traits first, and add a crate only when it supplies a feature the standard library lacks.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/reference/attributes/derive.html; https://rust-lang.github.io/api-guidelines/interoperability.html

### Rule 58: Declare fields in the type definition.

**Rule.** Declare every field in the type definition and assign it in the constructor.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
pub struct Config {
    retries: u32,
    timeout: std::time::Duration,
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch05-01-defining-structs.html; https://rust-lang.github.io/api-guidelines/

### Rule 59: Avoid runtime patching and other power features.

**Rule.** Avoid runtime patching and other power features; change the dependency or the design instead.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn apply(value: &mut Value) {
    *value = Value::default();
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/nomicon/; https://rust-lang.github.io/api-guidelines/

### Rule 60: Use trait bounds instead of type names.

**Rule.** State the operations the code needs as a trait bound instead of testing a type name at run time.

**Why.** The shared lint table turns the team's decisions into a build failure.

**Example.**

```rust
fn read<R: std::io::Read>(reader: R) -> std::io::Result<Vec<u8>> {
    let mut out = Vec::new();
    reader.read_to_end(&mut out)?;
    Ok(out)
}
```

**Does not apply.** This rule does not apply to generated code that the crate does not hand-write.

**Sources.** https://doc.rust-lang.org/book/ch10-02-traits.html; https://rust-lang.github.io/api-guidelines/type-safety.html
