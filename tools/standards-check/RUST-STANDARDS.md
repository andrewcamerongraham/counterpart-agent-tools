<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Rust standards

Apply the [shared architecture principles](ARCHITECTURE.md) during design and review.
Check who can change each operational limit and where its default is defined.

These are the shared Rust standards for the operator's repositories. A repository consumes them by release pin and copies the shipped lint and formatting settings.

## Quick reference

| Rule | In one line | Enforced by |
| --- | --- | --- |
| 1 | Casing conforms to RFC 430. | non_camel_case_types, non_snake_case, non_upper_case_globals, review, upper_case_acronyms |
| 2 | Name conversions and getters by their Rust conventions. | must_use_candidate, review, wrong_self_convention |
| 3 | Methods that build collections and iterators follow the collection conventions. | review |
| 4 | Name features and related items consistently. | review |
| 5 | Public types eagerly implement the common traits. | missing_debug_implementations, review |
| 6 | Use the standard conversion and collection traits. | from_over_into, review |
| 7 | Implement serde traits when serialization is part of the API. | review |
| 8 | Make public types `Send` and `Sync` where possible. | review |
| 9 | Define a public error type with `Display`, `Error`, and `source`. | result_large_err, review |
| 10 | Use the standard formatting and I/O traits for numbers and streams. | review |
| 11 | Follow the macro conventions for syntax, attributes, placement, visibility, and fragments. | review |
| 12 | Document the crate and give it a landing page. | missing_crate_level_docs, missing_docs, review |
| 13 | Document every public item with an example that runs. | review |
| 14 | Document errors, panics, and safety contracts. | missing_errors_doc, missing_panics_doc, missing_safety_doc, review |
| 15 | Justify every `unsafe` block with an `#[expect]` reason. | allow_attributes, allow_attributes_without_reason, review, unsafe_code |
| 16 | Use intra-doc links, hyperlinks, and US English spelling. | broken_intra_doc_links, review |
| 17 | List the common metadata and toolchain versions in `Cargo.toml`. | cargo_common_metadata, review |
| 18 | Keep release notes and hide implementation details. | review |
| 19 | Only smart pointers implement `Deref` and `DerefMut`, and add no inherent methods. | review |
| 20 | Put a conversion on the most specific type involved. | review |
| 21 | Use a method for a function with a clear receiver and no out-parameters. | review |
| 22 | Make operator overloads unsurprising. | review |
| 23 | Use static inherent constructors and implement `Default` when sensible. | new_without_default, review |
| 24 | Expose intermediate results and let the caller choose where to copy. | review |
| 25 | Use generics to minimize assumptions about parameters. | review |
| 26 | Keep traits object-safe when they may be used as a trait object. | review |
| 27 | Use newtypes to make values distinct. | review |
| 28 | Convey meaning through types, not `bool` or `Option` arguments. | review |
| 29 | Choose `Option` or `Result` deliberately for absence and failure. | review |
| 30 | Use `bitflags` for a set of flags, not an enum. | review |
| 31 | Use a builder to construct a complex value. | review |
| 32 | Validate arguments at the boundary and keep failures visible. | review |
| 33 | Make destructors never fail and give a blocking destructor an alternative. | review |
| 34 | Implement `Debug` for public types. | missing_debug_implementations, review |
| 35 | Make `Debug` output nonempty and errors printable. | review |
| 36 | Seal a trait that downstream crates must not implement. | review |
| 37 | Give a struct private fields. | review |
| 38 | Use a newtype to encapsulate implementation details. | review |
| 39 | Do not repeat a derived trait bound on a data structure. | review |
| 40 | Keep the public dependencies of a stable crate stable. | review |
| 41 | Keep the crate and its dependencies under a permissive license. | review |
| 42 | Resolve every correctness lint before merging. | eq_op, review |
| 43 | Review every suspicious lint finding. | mut_mut, review |
| 44 | Format Rust source with rustfmt and remove redundant parentheses. | max_width, newline_style, reorder_imports, review, rustfmt, unused_parens |
| 45 | Keep functions short and simple. | review, too-many-lines-threshold |
| 46 | Borrow inputs instead of cloning them. | needless_pass_by_value, ptr_arg, review |
| 47 | Use results and `#[must_use]` instead of ignoring them. | must_use_candidate, review, unused_must_use |
| 48 | Avoid lossy `as` casts. | cast_possible_truncation, cast_possible_wrap, cast_sign_loss, review |
| 49 | Expose only the API the crate promises. | review |
| 50 | Inherit the workspace lint table in every crate. | review, standards-check pins, standards-check shared-files, standards-check workspace-lints |
| 51 | Do not glob-import names. | review, wildcard_imports |
| 52 | Do not mutate module-level state. | review, static_mut_refs |
| 53 | Use iterator adapters and the container's own operations. | review |
| 54 | Cache a computed value with `OnceLock` or `OnceCell`. | review |
| 55 | Test truthiness directly. | bool_comparison, len_zero, review |
| 56 | Prefer generics and trait bounds to `dyn Any` and runtime type tests. | review |
| 57 | Use an enum for a closed set. | review |
| 58 | Bundle related options in a struct or builder. | review |
| 59 | Do not leave commented-out code. | review |
| 60 | Format arguments inline and log through a facade. | review, uninlined_format_args |
| 61 | Release resources with `Drop` or an explicit close. | review |
| 62 | Mark a TODO with a GitHub issue URL. | review |
| 63 | Name type parameters by convention. | review |
| 64 | Match exhaustively without a wildcard that hides a variant. | review |
| 65 | Derive the standard traits before reaching for a crate. | review |
| 66 | Declare fields in the type definition. | review |
| 67 | Avoid runtime patching and other power features. | review |
| 68 | Do not panic in non-test code. | allow-expect-in-tests, allow-indexing-slicing-in-tests, allow-panic-in-tests, allow-unwrap-in-tests, expect_used, indexing_slicing, panic, review, todo, unimplemented, unwrap_used |

## Naming

### Rule 1: Casing conforms to RFC 430.

**Rule.** Use the case form that RFC 430 assigns to each kind of name: `UpperCamelCase` for types, `snake_case` for functions and variables, and `SCREAMING_SNAKE_CASE` for constants.

**Why.** RFC 430 casing lets a reader tell a type, a function, and a constant apart at a glance.

**Example.**

```rust
pub struct HttpClient;
pub fn open_connection() {}
pub const MAX_RETRIES: u32 = 3;
```

**Does not apply.** This rule does not apply to a name that a foreign crate fixes, such as an external trait method.

**Sources.** https://rust-lang.github.io/rfcs/0430-finalizing-naming-conventions.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 2: Name conversions and getters by their Rust conventions.

**Rule.** Name a borrowing conversion `as_`, an expensive conversion `to_`, and a consuming conversion `into_`. Name a getter after the field it returns.

**Why.** A conversion prefix that states its cost lets a caller choose a call without reading the body.

**Example.**

```rust
impl Config {
    pub fn as_bytes(&self) -> &[u8] { &self.bytes }
    pub fn to_owned_config(&self) -> Config { self.clone() }
    pub fn into_bytes(self) -> Vec<u8> { self.bytes }
}
```

**Does not apply.** This rule does not apply to a conversion whose name the standard library trait already fixes, such as `From::from`.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 3: Methods that build collections and iterators follow the collection conventions.

**Rule.** Name an iterator-producing method `iter`, `iter_mut`, or `into_iter`, and give the iterator type a name that matches the method.

**Why.** A caller who knows the standard collection names can find the iterator method without a search.

**Example.**

```rust
impl Catalog {
    pub fn iter(&self) -> impl Iterator<Item = &Item> { self.items.iter() }
    pub fn into_iter(self) -> impl Iterator<Item = Item> { self.items.into_iter() }
}
```

**Does not apply.** This rule does not apply to a private helper that no caller outside the module names.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/std/iter/index.html

### Rule 4: Name features and related items consistently.

**Rule.** Give a feature a name that states what it adds and no placeholder word, and order the words in a group of related names the same way.

**Why.** A feature name and a consistent word order let a consumer find related options in a manifest.

**Example.**

```rust
#[cfg(feature = "tls-rustls")]
pub fn connect_tls() {}
```

**Does not apply.** This rule does not apply to a feature name that a published dependency already fixes.

**Sources.** https://rust-lang.github.io/api-guidelines/naming.html; https://doc.rust-lang.org/cargo/reference/features.html

## Interoperability

### Rule 5: Public types eagerly implement the common traits.

**Rule.** Implement `Debug`, `Clone`, `PartialEq`, `Eq`, `Hash`, `PartialOrd`, and `Ord` when the type supports them.

**Why.** The common traits let generic code accept the type without a special case.

**Example.**

```rust
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply to a type that cannot support one of the traits, such as a type that holds a file handle.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/fmt/trait.Debug.html

### Rule 6: Use the standard conversion and collection traits.

**Rule.** Implement `From` rather than `Into`, implement `AsRef` and `AsMut` for a cheap reference conversion, and implement `FromIterator` and `Extend` for a collection.

**Why.** The standard conversion and collection traits let generic code build and convert the type without a special case.

**Example.**

```rust
impl From<u64> for Key {
    fn from(value: u64) -> Self { Self(value) }
}
```

**Does not apply.** This rule does not apply to a conversion that can fail; that conversion belongs in `TryFrom`.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/convert/trait.From.html

### Rule 7: Implement serde traits when serialization is part of the API.

**Rule.** Derive the serde traits only when serialization is part of the API that the crate promises. The serde crate is the standard choice because the standard library has no serialization traits.

**Why.** A serialization trait on the public type lets a consumer persist it without a private adapter.

**Example.**

```rust
#[derive(serde::Serialize, serde::Deserialize)]
pub struct Record {
    pub id: u64,
}
```

**Does not apply.** This rule does not apply to a type that the crate keeps private.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://serde.rs/

### Rule 8: Make public types `Send` and `Sync` where possible.

**Rule.** Keep a public type `Send` and `Sync` unless a field genuinely prevents it.

**Why.** A `Send` and `Sync` type can move between threads and be shared, which a consumer often needs.

**Example.**

```rust
pub struct Counter(std::sync::atomic::AtomicU64);
```

**Does not apply.** This rule does not apply to a type that wraps a handle the platform will not share, such as a raw thread handle.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/marker/trait.Send.html

### Rule 9: Define a public error type with `Display`, `Error`, and `source`.

**Rule.** Define one public error type that implements `Display` and `Error` and exposes its cause through `source`. Define it with the standard library alone; use a crate such as `thiserror` only when its derive removes enough boilerplate to justify the dependency.

**Why.** An error type with a `source` chain lets a caller report the original failure, not only the outer one.

**Example.**

```rust
impl std::error::Error for ParseError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        self.cause.as_deref()
    }
}
```

**Does not apply.** This rule does not apply to a private error type that never leaves the crate.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/error/trait.Error.html

### Rule 10: Use the standard formatting and I/O traits for numbers and streams.

**Rule.** Implement the standard formatting traits, including `Hex`, `Octal`, and `Binary`, for a binary number, and take `R: Read` and `W: Write` by value for a generic stream function.

**Why.** The standard formatting and I/O traits let a caller use the type with `format!` and with any reader or writer.

**Example.**

```rust
pub fn copy<R: std::io::Read, W: std::io::Write>(
    mut reader: R,
    mut writer: W,
) -> std::io::Result<u64> {
    std::io::copy(&mut reader, &mut writer)
}
```

**Does not apply.** This rule does not apply to a private number type that the crate never formats.

**Sources.** https://rust-lang.github.io/api-guidelines/interoperability.html; https://doc.rust-lang.org/std/fmt/index.html

## Macros

### Rule 11: Follow the macro conventions for syntax, attributes, placement, visibility, and fragments.

**Rule.** Make macro input evoke its output, compose with attributes, work where items work, respect visibility, and accept flexible type fragments.

**Why.** A macro that follows the item conventions composes with tools and attributes.

**Example.**

```rust
macro_rules! make_getter {
    ($name:ident) => {
        pub fn $name(&self) -> &str { &self.$name }
    };
}
```

**Does not apply.** This rule does not apply to a private macro that is used in one module.

**Sources.** https://rust-lang.github.io/api-guidelines/macros.html; https://doc.rust-lang.org/reference/macros-by-example.html

## Documentation

### Rule 12: Document the crate and give it a landing page.

**Rule.** Document the crate in detail with an example, give its root a landing page that explains its use, and document every public item.

**Why.** A crate-level example and a complete public surface let a new caller start without reading the source.

**Example.**

```rust
#![doc = include_str!("../README.md")]
pub fn run() {}
```

**Does not apply.** This rule does not apply to a binary-only crate that exposes no public library API.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

### Rule 13: Document every public item with an example that runs.

**Rule.** Give every public item an example that runs as a rustdoc test, and write the example with `?` instead of `unwrap` or the removed `try!` macro.

**Why.** An example that runs as a doc test proves the documented call still compiles and returns the shown value.

**Example.**

```rust
/// Parses a decimal count.
///
/// ```
/// # fn main() -> Result<(), Box<dyn std::error::Error>> {
/// assert_eq!(parse("3")?, 3);
/// # Ok(())
/// # }
/// ```
pub fn parse(text: &str) -> Result<u32, ParseError> {
    text.parse().map_err(Into::into)
}
```

**Does not apply.** This rule does not apply to a public item whose behavior no example can show, such as a trait with no method.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

### Rule 14: Document errors, panics, and safety contracts.

**Rule.** Document the error conditions, the panic conditions, and the safety contract of every public function that has them.

**Why.** A caller can handle an error, avoid a panic, and uphold a safety contract only when the documentation states it.

**Example.**

```rust
/// Reads a byte at `position`.
///
/// # Errors
/// Returns an error when `position` is outside the buffer.
pub fn byte_at(&self, position: usize) -> Result<u8, RangeError> {
    self.get(position)
}
```

**Does not apply.** This rule does not apply to a public function that cannot fail, panic, or require a safety contract.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/clippy/lints.html

### Rule 15: Justify every `unsafe` block with an `#[expect]` reason.

**Rule.** Justify `unsafe` code and any lint suppression with the `reason` of an `#[expect]` attribute, and never suppress a correctness or safety finding. A `pub` `unsafe fn` documents its contract in a `# Safety` section of its `///` doc comment; any other `unsafe` item states the contract in the `reason`.

**Why.** A recorded reason lets a reviewer check that the unsafe operation is sound and still needed.

**Example.**

```rust
#[expect(unsafe_code, reason = "calls the platform allocator")]
unsafe { platform_alloc() };
```

**Does not apply.** This rule does not apply to generated code that carries its own documented safety contract.

**Sources.** https://rust-lang.github.io/api-guidelines/necessities.html; https://doc.rust-lang.org/reference/attributes/diagnostics.html

### Rule 16: Use intra-doc links, hyperlinks, and US English spelling.

**Rule.** Link a related item with an intra-doc link, link external prose to the source that supports it, and use US English spelling in identifiers and documentation.

**Why.** A link points a reader to the exact item or source, and one spelling avoids a needless difference.

**Example.**

```rust
/// See [`Config::new`] and <https://doc.rust-lang.org/std/result/>.
pub fn load() {}
```

**Does not apply.** This rule does not apply to a private item whose documentation no reader sees.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/write-documentation/linking-to-items-by-name.html

### Rule 17: List the common metadata and toolchain versions in `Cargo.toml`.

**Rule.** List the common metadata in `Cargo.toml`, and declare the edition and the minimum supported Rust version and keep them current.

**Why.** A consumer finds the license, repository, edition, and minimum Rust version in the manifest before building.

**Example.**

```rust
const NAME: &str = env!("CARGO_PKG_NAME");
const VERSION: &str = env!("CARGO_PKG_VERSION");
```

**Does not apply.** This rule does not apply to a crate that a workspace manifest describes in full.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/cargo/reference/manifest.html

### Rule 18: Keep release notes and hide implementation details.

**Rule.** Write release notes for each release and hide implementation detail from the public documentation.

**Why.** Release notes tell a consumer what changed, and hidden detail keeps the public surface small.

**Example.**

```rust
#[doc(hidden)]
pub mod internal {
    pub fn helper() {}
}
```

**Does not apply.** This rule does not apply to an internal crate that the workspace never publishes.

**Sources.** https://rust-lang.github.io/api-guidelines/documentation.html; https://doc.rust-lang.org/rustdoc/

## Predictability

### Rule 19: Only smart pointers implement `Deref` and `DerefMut`, and add no inherent methods.

**Rule.** Implement `Deref` and `DerefMut` only for a smart pointer, and do not add an inherent method to a smart pointer that the wrapped type already provides.

**Why.** A deref that is not a smart pointer, or an added method, surprises a caller who expects the wrapped type's API.

**Example.**

```rust
impl<T> std::ops::Deref for Handle<T> {
    type Target = T;
    fn deref(&self) -> &T { &self.value }
}
```

**Does not apply.** This rule does not apply to an internal helper type that the crate never exposes.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/ops/trait.Deref.html

### Rule 20: Put a conversion on the most specific type involved.

**Rule.** Put a conversion on the type that owns the most information, so a caller does not convert through an unrelated type.

**Why.** A conversion on the most specific type keeps the knowledge of both types in one place.

**Example.**

```rust
impl From<RawConfig> for Config {
    fn from(raw: RawConfig) -> Self { Self { retries: raw.retries } }
}
```

**Does not apply.** This rule does not apply when the conversion needs information that neither type owns.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/convert/trait.From.html

### Rule 21: Use a method for a function with a clear receiver and no out-parameters.

**Rule.** Make a function with a clear receiver a method, and return a value instead of writing through an out-parameter.

**Why.** A method names its receiver, and a returned value lets a caller see the result in the type.

**Example.**

```rust
impl Parser {
    pub fn parse(&self, text: &str) -> Result<Ast, ParseError> {
        self.parse_inner(text)
    }
}
```

**Does not apply.** This rule does not apply to a free function whose first argument is not the subject of the operation.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/reference/items/associated-items.html

### Rule 22: Make operator overloads unsurprising.

**Rule.** Implement an operator only when its usual meaning holds, and return the type a caller expects from that operator.

**Why.** An operator that keeps its usual meaning lets a reader understand an expression without reading the implementation.

**Example.**

```rust
impl std::ops::Add for Meters {
    type Output = Meters;
    fn add(self, other: Meters) -> Meters { Meters(self.0 + other.0) }
}
```

**Does not apply.** This rule does not apply to a private type that no expression outside the module uses.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/ops/index.html

### Rule 23: Use static inherent constructors and implement `Default` when sensible.

**Rule.** Make a constructor a static inherent method, and implement `Default` when the type has a sensible default.

**Why.** A static constructor is easy to find, and `Default` lets generic code create the value.

**Example.**

```rust
impl Config {
    pub fn new() -> Self { Self { retries: 3 } }
}
impl Default for Config {
    fn default() -> Self { Self::new() }
}
```

**Does not apply.** This rule does not apply to a type that has no sensible default value.

**Sources.** https://rust-lang.github.io/api-guidelines/predictability.html; https://doc.rust-lang.org/std/default/trait.Default.html

## Flexibility

### Rule 24: Expose intermediate results and let the caller choose where to copy.

**Rule.** Expose an intermediate result that a caller may need, and take a borrowed input when the caller should decide where to copy it.

**Why.** An exposed intermediate result avoids duplicate work, and a borrowed input lets the caller keep ownership.

**Example.**

```rust
pub fn parse_prefix(text: &str) -> (&str, &str) {
    text.split_at(1)
}
```

**Does not apply.** This rule does not apply when the intermediate result is an implementation detail that no caller can use.

**Sources.** https://rust-lang.github.io/api-guidelines/flexibility.html; https://doc.rust-lang.org/std/primitive.str.html

### Rule 25: Use generics to minimize assumptions about parameters.

**Rule.** Use a generic parameter and a trait bound when a function needs only part of a type's behavior.

**Why.** A generic bound states the least a parameter must support, so more callers can use the function.

**Example.**

```rust
pub fn first<T>(items: &[T]) -> Option<&T> {
    items.first()
}
```

**Does not apply.** This rule does not apply when the function needs the concrete type to do its work.

**Sources.** https://rust-lang.github.io/api-guidelines/flexibility.html; https://doc.rust-lang.org/book/ch10-00-generics.html

### Rule 26: Keep traits object-safe when they may be used as a trait object.

**Rule.** Keep a trait object-safe when a caller may need to store different implementations behind one pointer.

**Why.** An object-safe trait lets a caller use `dyn Trait`, and a trait that cannot be object-safe is a documented limit.

**Example.**

```rust
pub trait Render {
    fn render(&self) -> String;
}
```

**Does not apply.** This rule does not apply to a trait that the crate never uses as a trait object.

**Sources.** https://rust-lang.github.io/api-guidelines/flexibility.html; https://doc.rust-lang.org/reference/items/traits.html

## Type safety

### Rule 27: Use newtypes to make values distinct.

**Rule.** Wrap a value in a newtype when it must not be confused with another value of the same primitive type.

**Why.** A newtype makes the compiler reject a mix-up that two values of the same primitive type would allow.

**Example.**

```rust
pub struct Meters(pub f64);
pub struct Seconds(pub f64);
```

**Does not apply.** This rule does not apply to a value that never leaves one function.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/reference/types.html

### Rule 28: Convey meaning through types, not `bool` or `Option` arguments.

**Rule.** Give a meaningful argument its own type instead of a `bool` or a bare `Option` that a caller can misread.

**Why.** A named type makes a call site read as its meaning and makes the compiler reject a swapped argument.

**Example.**

```rust
pub struct Retries(u32);
pub fn connect(address: &str, retries: Retries) {}
```

**Does not apply.** This rule does not apply to a private call whose argument order is obvious at the one call site.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/reference/types.html

### Rule 29: Choose `Option` or `Result` deliberately for absence and failure.

**Rule.** Use `Option` for a value that can be absent and `Result` for an operation that can fail. Use `Option<(A, B)>` for two values that are absent together.

**Why.** A deliberate choice between absence and failure tells a caller what a `None` or an `Err` means.

**Example.**

```rust
fn range(bounds: Option<(u32, u32)>) -> Option<u32> {
    bounds.map(|(start, end)| end - start)
}
```

**Does not apply.** This rule does not apply to a private helper whose caller already knows the value is present.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/std/option/enum.Option.html

### Rule 30: Use `bitflags` for a set of flags, not an enum.

**Rule.** Represent a set of flags with the `bitflags` crate, which supplies the set operations, or with a newtype of an integer and named constants when the crate cannot add a dependency. An enum models exactly one variant, not a combination.

**Why.** A flag set must hold several values at once, and an enum cannot.

**Example.**

```rust
bitflags::bitflags! {
    pub struct Permissions: u8 {
        const READ = 0b001;
        const WRITE = 0b010;
    }
}
```

**Does not apply.** This rule does not apply to a closed set where exactly one variant is valid at a time.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://docs.rs/bitflags/latest/bitflags/

### Rule 31: Use a builder to construct a complex value.

**Rule.** Use a builder when a value has many optional parts, so a caller sets each part by name.

**Why.** A builder makes a long construction readable and keeps each step type checked.

**Example.**

```rust
pub struct ConfigBuilder { retries: u32 }
impl ConfigBuilder {
    pub fn retries(mut self, retries: u32) -> Self {
        self.retries = retries;
        self
    }
    pub fn build(self) -> Config { Config { retries: self.retries } }
}
```

**Does not apply.** This rule does not apply to a value with one or two required parts that a plain constructor states clearly.

**Sources.** https://rust-lang.github.io/api-guidelines/type-safety.html; https://doc.rust-lang.org/book/ch05-00-structs.html

## Dependability

### Rule 32: Validate arguments at the boundary and keep failures visible.

**Rule.** Validate input at the boundary, build a value only through a constructor or `TryFrom` that rejects invalid input, and return a visible failure instead of a success-shaped empty value.

**Why.** A boundary check keeps an invalid value out of the type, and a visible failure lets the caller act.

**Example.**

```rust
impl TryFrom<i64> for Port {
    type Error = PortError;
    fn try_from(value: i64) -> Result<Self, Self::Error> {
        u16::try_from(value).map(Self).map_err(|_| PortError)
    }
}
```

**Does not apply.** This rule does not apply to an internal helper that receives a value its caller already validated.

**Sources.** https://rust-lang.github.io/api-guidelines/dependability.html; https://doc.rust-lang.org/std/convert/trait.TryFrom.html

### Rule 33: Make destructors never fail and give a blocking destructor an alternative.

**Rule.** Make a destructor infallible, and provide an explicit close when closing a resource can fail or block.

**Why.** A destructor that cannot fail cannot lose a failure, and an explicit close lets a caller handle a failure or a wait.

**Example.**

```rust
impl Drop for Handle {
    fn drop(&mut self) {
        let _ = self.inner.flush();
    }
}
```

**Does not apply.** This rule does not apply to a type that owns no resource.

**Sources.** https://rust-lang.github.io/api-guidelines/dependability.html; https://doc.rust-lang.org/std/ops/trait.Drop.html

## Debuggability

### Rule 34: Implement `Debug` for public types.

**Rule.** Implement `Debug` for every public type so a log or a test failure can show it.

**Why.** A printable type can be diagnosed in a log or a test failure.

**Example.**

```rust
#[derive(Debug)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply to a type whose fields must stay secret, such as a private key.

**Sources.** https://rust-lang.github.io/api-guidelines/debuggability.html; https://doc.rust-lang.org/std/fmt/trait.Debug.html

### Rule 35: Make `Debug` output nonempty and errors printable.

**Rule.** Give `Debug` output that names the value, and implement `Display` and `Error` for an error type so a reader can print it and inspect its cause.

**Why.** A nonempty `Debug` and a printable error let a reader identify the value and the failure.

**Example.**

```rust
impl std::fmt::Display for ParseError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("invalid number")
    }
}
```

**Does not apply.** This rule does not apply to a private type that no log or error message shows.

**Sources.** https://rust-lang.github.io/api-guidelines/debuggability.html; https://doc.rust-lang.org/std/error/trait.Error.html

## Future proofing

### Rule 36: Seal a trait that downstream crates must not implement.

**Rule.** Seal a trait with a private supertrait when a downstream crate must not implement it.

**Why.** A sealed trait lets the crate add a method without breaking an outside implementation.

**Example.**

```rust
mod private { pub trait Sealed {} }
pub trait Render: private::Sealed {
    fn render(&self) -> String;
}
```

**Does not apply.** This rule does not apply to a trait that the crate intends a downstream crate to implement.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/items/traits.html

### Rule 37: Give a struct private fields.

**Rule.** Keep the fields of a public struct private and expose the values through accessors.

**Why.** Private fields let the crate change the representation without a breaking change.

**Example.**

```rust
pub struct Config {
    retries: u32,
}
impl Config {
    pub fn retries(&self) -> u32 { self.retries }
}
```

**Does not apply.** This rule does not apply to a plain data struct that is meant to be built with a struct literal.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/visibility-and-privacy.html

### Rule 38: Use a newtype to encapsulate implementation details.

**Rule.** Wrap an implementation detail in a newtype so the public type does not expose the detail.

**Why.** A newtype hides the representation, so the crate can change it without a breaking change.

**Example.**

```rust
pub struct Id(String);
impl Id {
    pub fn as_str(&self) -> &str { &self.0 }
}
```

**Does not apply.** This rule does not apply to a type whose representation is the API, such as a plain tuple of public values.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/types.html

### Rule 39: Do not repeat a derived trait bound on a data structure.

**Rule.** Do not repeat on a data structure a trait bound that the derived implementation already states.

**Why.** A repeated bound is redundant and can reject a type that the derive would accept.

**Example.**

```rust
#[derive(Clone)]
pub struct Wrapper<T> {
    value: T,
}
```

**Does not apply.** This rule does not apply to a bound that an inherent method needs and the derive does not state.

**Sources.** https://rust-lang.github.io/api-guidelines/future-proofing.html; https://doc.rust-lang.org/reference/attributes/derive.html

## Necessities

### Rule 40: Keep the public dependencies of a stable crate stable.

**Rule.** Do not expose a type from a dependency that the crate does not promise to keep at a stable version, and re-export it behind the crate's own type when the dependency may change.

**Why.** A stable public dependency lets a consumer rely on the type without tracking a second version.

**Example.**

```rust
pub struct Timestamp(u64);
impl From<std::time::SystemTime> for Timestamp {
    fn from(value: std::time::SystemTime) -> Self {
        Self(value.duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs()))
    }
}
```

**Does not apply.** This rule does not apply to a dependency that the crate intentionally makes part of its public contract.

**Sources.** https://rust-lang.github.io/api-guidelines/necessities.html; https://doc.rust-lang.org/cargo/reference/semver.html

### Rule 41: Keep the crate and its dependencies under a permissive license.

**Rule.** Choose a permissive license for the crate, and check that every dependency uses a compatible license.

**Why.** A permissive license lets a consumer use and redistribute the crate without a legal review.

**Example.**

```rust
pub const LICENSE: &str = env!("CARGO_PKG_LICENSE");
```

**Does not apply.** This rule does not apply to a private crate that the workspace never distributes.

**Sources.** https://rust-lang.github.io/api-guidelines/necessities.html; https://doc.rust-lang.org/cargo/reference/manifest.html

## Lint groups

### Rule 42: Resolve every correctness lint before merging.

**Rule.** Fix a finding from the clippy correctness group instead of suppressing it.

**Why.** A correctness finding marks a construct that is probably wrong in every case, so a fix is safer than a suppression.

**Example.**

```rust
fn compare(left: i32, right: i32) -> bool {
    left == right
}
```

**Does not apply.** This rule applies to generated code too: change the generator, and never suppress a correctness finding.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 43: Review every suspicious lint finding.

**Rule.** Read a finding from the clippy suspicious group and change the code or record why it is intended.

**Why.** A suspicious finding marks a construct that is often a mistake, so a reader must decide.

**Example.**

```rust
fn bump(value: &mut &mut i32) {
    **value += 1;
}
```

**Does not apply.** This rule does not apply to a construct whose intent the crate records with a reason.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 44: Format Rust source with rustfmt and remove redundant parentheses.

**Rule.** Let rustfmt own layout, line width, line endings, and import order, and remove parentheses that add no grouping.

**Why.** One formatter removes layout debate and keeps a diff about behavior, and a redundant pair of parentheses hides the expression's structure.

**Example.**

```rust
fn total(left: i32, right: i32) -> i32 {
    left + right
}
```

**Does not apply.** This rule does not apply to a code block that a macro expands and rustfmt cannot format.

**Sources.** https://rust-lang.github.io/rustfmt/; https://github.com/rust-lang/rustfmt/blob/master/Configurations.md

### Rule 45: Keep functions short and simple.

**Rule.** Keep a function short and shallow, name the parts of a complex condition, and return early or use `?` instead of nesting.

**Why.** A short function with named condition parts is easier to read and to test.

**Example.**

```rust
fn depth(node: &Node) -> usize {
    match node {
        Node::Leaf => 1,
        Node::Branch(left, right) => 1 + depth(left).max(depth(right)),
    }
}
```

**Does not apply.** This rule does not apply to a generated function that no person maintains.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 46: Borrow inputs instead of cloning them.

**Rule.** Take `&str`, `&[T]`, or another borrowed input when the function does not consume it, and avoid a needless clone.

**Why.** A borrowed input avoids an allocation and lets the caller keep ownership.

**Example.**

```rust
fn first(items: &[Item]) -> Option<&Item> {
    items.first()
}
```

**Does not apply.** This rule does not apply when the function stores the value and must own it.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/flexibility.html

### Rule 47: Use results and `#[must_use]` instead of ignoring them.

**Rule.** Mark a result `#[must_use]` and do not discard it without an explicit reason.

**Why.** A `#[must_use]` result makes the compiler warn when a caller ignores a value it should handle.

**Example.**

```rust
#[must_use]
pub fn parse(text: &str) -> Result<i32, ParseError> {
    text.parse().map_err(Into::into)
}
```

**Does not apply.** This rule does not apply to a result that the caller intentionally discards in a test.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/reference/attributes/diagnostics.html

### Rule 48: Avoid lossy `as` casts.

**Rule.** Replace a lossy `as` cast with `TryFrom` or a checked conversion that reports a failure.

**Why.** A checked conversion reports a value that does not fit instead of silently wrapping or truncating it.

**Example.**

```rust
fn narrow(raw: u32) -> Result<u8, std::num::TryFromIntError> {
    u8::try_from(raw)
}
```

**Does not apply.** This rule does not apply to a widening `as` cast that cannot lose a value, such as `u8 as u32`.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/std/convert/trait.TryFrom.html

### Rule 49: Expose only the API the crate promises.

**Rule.** Keep an item private or `pub(crate)` until the crate promises it as public API.

**Why.** A small promised surface is easier to keep stable and to document.

**Example.**

```rust
pub(crate) fn helper() {}
pub fn run() { helper() }
```

**Does not apply.** This rule does not apply to a crate that publishes every item by design.

**Sources.** https://doc.rust-lang.org/reference/visibility-and-privacy.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 50: Inherit the workspace lint table in every crate.

**Rule.** Pin the shared release, copy its workspace lint table into the root manifest, and set `lints.workspace = true` in every crate.

**Why.** A workspace table applies the same lints to every crate, and an inherited table keeps a crate from losing them.

**Example.**

```rust
const ROOT_MANIFEST: &str = r#"
[workspace.lints.clippy]
pedantic = { level = "warn", priority = -1 }
"#;

const CRATE_MANIFEST: &str = r#"
[lints]
workspace = true
"#;
```

**Does not apply.** This rule does not apply to a crate that the workspace manifest does not include.

**Sources.** https://doc.rust-lang.org/cargo/reference/workspaces.html; https://doc.rust-lang.org/cargo/reference/manifest.html

### Rule 51: Do not glob-import names.

**Rule.** Import each name explicitly instead of with a glob.

**Why.** An explicit import shows where a name comes from and fails when the name disappears.

**Example.**

```rust
use crate::config::Config;
use std::io::Read;
```

**Does not apply.** This rule does not apply to a test module that imports a crate's own test helpers.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/reference/items/use-declarations.html

### Rule 52: Do not mutate module-level state.

**Rule.** Avoid `static mut` and interior-mutable statics; use a synchronization primitive when shared state is required.

**Why.** A mutable static is shared by every thread, so a race is easy and a review cannot see it.

**Example.**

```rust
static CONFIG: std::sync::OnceLock<Config> = std::sync::OnceLock::new();
```

**Does not apply.** This rule does not apply to a constant that the program never mutates.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/std/sync/struct.OnceLock.html

### Rule 53: Use iterator adapters and the container's own operations.

**Rule.** Use an iterator adapter for a simple transform and the container's own method for a lookup or update.

**Why.** An adapter states the transform in one expression, and a container method uses the implementation's own knowledge.

**Example.**

```rust
let names: Vec<String> = items.iter().map(Item::name).collect();
```

**Does not apply.** This rule does not apply when a plain loop states an early exit more clearly.

**Sources.** https://doc.rust-lang.org/std/iter/index.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 54: Cache a computed value with `OnceLock` or `OnceCell`.

**Rule.** Compute a fixed value once with `OnceLock` or `OnceCell` instead of recomputing it on each access.

**Why.** A once cell keeps a derived value fixed and removes a repeated computation.

**Example.**

```rust
static LIMIT: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
```

**Does not apply.** This rule does not apply to a value that must change after the first access.

**Sources.** https://rust-lang.github.io/api-guidelines/checklist.html; https://doc.rust-lang.org/std/sync/struct.OnceLock.html

### Rule 55: Test truthiness directly.

**Rule.** Test a boolean directly and test emptiness with `is_empty` rather than a comparison.

**Why.** A direct test states the condition without a comparison that a reader must decode.

**Example.**

```rust
if items.is_empty() {
    return;
}
if flag {
    return;
}
```

**Does not apply.** This rule does not apply to a comparison that a domain type defines for a reason.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 56: Prefer generics and trait bounds to `dyn Any` and runtime type tests.

**Rule.** State the operations the code needs as a trait bound instead of erasing the type to `dyn Any` or testing a type name at run time.

**Why.** A trait bound checks the operation at compile time, and a runtime type test defers the failure.

**Example.**

```rust
fn first<T>(items: &[T]) -> Option<&T> {
    items.first()
}
```

**Does not apply.** This rule does not apply at an untyped boundary where the type is genuinely unknown.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://doc.rust-lang.org/book/ch10-02-traits.html

### Rule 57: Use an enum for a closed set.

**Rule.** Model a closed set of cases as an enum so the compiler rejects an unknown case. The compiler also rejects two equal explicit discriminants, so an enum value is unique by construction.

**Why.** An enum makes a closed set explicit and lets the compiler check every case.

**Example.**

```rust
pub enum Shape {
    Circle(f64),
    Square(f64),
}
```

**Does not apply.** This rule does not apply to an open set that a caller may extend.

**Sources.** https://doc.rust-lang.org/book/ch06-00-enums.html; https://rust-lang.github.io/api-guidelines/type-safety.html

### Rule 58: Bundle related options in a struct or builder.

**Rule.** Bundle related options in a struct with named typed fields, or in a builder, instead of a map of strings or a long parameter list.

**Why.** A named struct makes each option visible and type checked at the call site.

**Example.**

```rust
pub struct Options {
    pub retries: u32,
    pub timeout: std::time::Duration,
}
```

**Does not apply.** This rule does not apply to one or two options that a plain function parameter states clearly.

**Sources.** https://doc.rust-lang.org/book/ch05-00-structs.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 59: Do not leave commented-out code.

**Rule.** Delete commented-out code and keep only a note that a reader needs.

**Why.** Disabled code hides in a diff and rots, while version control keeps the old form.

**Example.**

```rust
fn run() -> i32 {
    1
}
```

**Does not apply.** This rule does not apply to a code sample inside documentation that explains an API.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 60: Format arguments inline and log through a facade.

**Rule.** Put format arguments inline, and log through a logging facade instead of `println!`. The `log` crate is the facade that lets the binary choose the backend.

**Why.** An inline argument names the value beside its placeholder, and a facade lets the binary choose where logs go.

**Example.**

```rust
log::info!("loaded {count} records");
```

**Does not apply.** This rule does not apply to a command-line program that prints its only output.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://docs.rs/log/latest/log/

### Rule 61: Release resources with `Drop` or an explicit close.

**Rule.** Release a resource with `Drop`, and add an explicit close when closing can fail or block.

**Why.** `Drop` releases the resource on every path, and an explicit close handles the failure or the wait.

**Example.**

```rust
impl Drop for FileHandle {
    fn drop(&mut self) {
        let _ = self.file.flush();
    }
}
```

**Does not apply.** This rule does not apply to a value that holds no resource.

**Sources.** https://doc.rust-lang.org/std/ops/trait.Drop.html; https://rust-lang.github.io/api-guidelines/dependability.html

### Rule 62: Mark a TODO with a GitHub issue URL.

**Rule.** Write a TODO comment that holds a GitHub issue URL, so the work has an owner.

**Why.** A linked issue keeps the remaining work visible and gives the comment a live owner.

**Example.**

```rust
// TODO: https://github.com/example/project/issues/12
```

**Does not apply.** This rule does not apply to a note that is not a promise of later work.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 63: Name type parameters by convention.

**Rule.** Name a type parameter by its role, such as `T` for a value, `K` and `V` for a map, or a descriptive name.

**Why.** A conventional type-parameter name tells a reader the role of the type without reading its bounds.

**Example.**

```rust
fn first<T>(items: &[T]) -> Option<&T> {
    items.first()
}
```

**Does not apply.** This rule does not apply to a type parameter whose role only a longer name states.

**Sources.** https://doc.rust-lang.org/book/ch10-00-generics.html; https://rust-lang.github.io/api-guidelines/naming.html

### Rule 64: Match exhaustively without a wildcard that hides a variant.

**Rule.** Match every variant explicitly and avoid a wildcard arm that would hide a new variant.

**Why.** An explicit match makes the compiler report a new variant, and a wildcard hides it.

**Example.**

```rust
match event {
    Event::Started => start(),
    Event::Stopped => stop(),
}
```

**Does not apply.** This rule does not apply to a match over an open set that genuinely accepts unknown values.

**Sources.** https://doc.rust-lang.org/book/ch06-02-match.html; https://rust-lang.github.io/api-guidelines/type-safety.html

### Rule 65: Derive the standard traits before reaching for a crate.

**Rule.** Derive the standard traits first, and add a crate only when it supplies a feature the standard library lacks.

**Why.** A standard derive has no dependency cost and covers the common case.

**Example.**

```rust
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Key(pub u64);
```

**Does not apply.** This rule does not apply when the crate needs a behavior that no standard derive supplies.

**Sources.** https://doc.rust-lang.org/reference/attributes/derive.html; https://rust-lang.github.io/api-guidelines/interoperability.html

### Rule 66: Declare fields in the type definition.

**Rule.** Declare every field in the type definition and assign it in the constructor.

**Why.** A declared field is visible to a reader and checked by the compiler.

**Example.**

```rust
pub struct Config {
    retries: u32,
    timeout: std::time::Duration,
}
```

**Does not apply.** This rule does not apply to a type whose fields are generated by a macro.

**Sources.** https://doc.rust-lang.org/book/ch05-01-defining-structs.html; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 67: Avoid runtime patching and other power features.

**Rule.** Avoid runtime patching and other power features; change the dependency or the design instead.

**Why.** A power feature hides a design problem and is hard for a reader to verify.

**Example.**

```rust
trait Handler {
    fn handle(&self, value: i32) -> i32;
}

fn dispatch(handler: &dyn Handler, value: i32) -> i32 {
    handler.handle(value)
}
```

**Does not apply.** This rule does not apply to a platform binding whose only interface is unsafe.

**Sources.** https://doc.rust-lang.org/nomicon/; https://rust-lang.github.io/api-guidelines/checklist.html

### Rule 68: Do not panic in non-test code.

**Rule.** Report a recoverable failure with `Result` instead of `unwrap`, `expect`, `panic!`, `todo!`, `unimplemented!`, or an unchecked index. Test code is excluded for `unwrap`, `expect`, `panic!` and indexing by `allow-unwrap-in-tests`, `allow-expect-in-tests`, `allow-panic-in-tests` and `allow-indexing-slicing-in-tests`; `todo!` and `unimplemented!` stay reported everywhere.

**Why.** A library that reports failure instead of aborting lets the caller decide what to do.

**Example.**

```rust
fn index(items: &[u8], position: usize) -> Option<u8> {
    items.get(position).copied()
}
```

**Does not apply.** This rule does not apply to `unwrap`, `expect`, `panic!` or indexing in test code, which the four test keys exclude, or to a documented invariant that a panic enforces.

**Sources.** https://doc.rust-lang.org/clippy/lints.html; https://rust-lang.github.io/api-guidelines/dependability.html
