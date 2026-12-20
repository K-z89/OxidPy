<div align="center">

# 🦀 OxidPy V1

### Write Python. Generate Rust. Go Native.

An experimental AST-powered Python-to-Rust compiler
with a native dynamic value runtime.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Rust](https://img.shields.io/badge/Rust-1.77%2B-orange?logo=rust)
![License](https://img.shields.io/badge/License-MIT-green)
![Status](https://img.shields.io/badge/Status-Experimental-yellow)
![Version](https://img.shields.io/badge/Version-1.0.0--dev.9-blue)

</div>

---

## Overview

OxidPy is an experimental source-to-source compiler
that translates a subset of Python into standalone Rust.

It uses Python's built-in AST parser and a native Rust
runtime to implement dynamic values, collections,
functions and basic object-oriented programming.

No AI API is required.

No embedded CPython interpreter is required by
the generated Rust program.

## Features

- Python AST parsing
- Native Rust source generation
- Dynamic value representation
- User-defined functions
- Recursive functions
- Basic classes and instance methods
- Lists, tuples, sets and dictionaries
- Negative indexing and slicing
- List comprehensions
- Conditional expressions
- Chained comparisons
- Basic f-strings
- Dynamic variable reassignment
- Conservative constant folding
- Cargo project generation
- Graphviz AST visualization
- Native performance benchmarks
- Differential testing
- Source ZIP packaging
- Cross-platform CI configuration

## Requirements

- Python 3.10+
- Rust 1.77+ recommended
- Cargo for Cargo project builds
- Rustfmt for optional formatting

The compiler uses the Python standard library.

The generated Rust source uses the Rust standard library.

## Quick Start

```bash
git clone https://github.com/YOUR_USERNAME/oxidpy.git

cd oxidpy

python oxidpy.py doctor

python oxidpy.py init

python oxidpy.py run examples/demo.py
```

## Example

```python
class User:
    def __init__(self, name):
        self.name = name

    def greet(self):
        print(f"Hello {self.name}!")


user = User("Rust")

user.greet()
```

Translate:

```bash
python oxidpy.py convert example.py
```

Compile:

```bash
python oxidpy.py build example.py --release
```

Run:

```bash
python oxidpy.py run example.py --release
```

## CLI

| Command | Description |
|---|---|
| doctor | Environment diagnostics |
| init | Generate example files |
| convert | Generate Rust source |
| check | Check Rust compilation |
| build | Generate a native executable |
| run | Compile and run |
| cargo | Generate a Cargo project |
| ast | Print the Python AST |
| graph | Generate a Graphviz DOT file |
| benchmark | Compare Python and Rust execution |
| package | Generate a source ZIP archive |

## Compiler Architecture

```text
Python Source
      |
      v
 Python AST
      |
      v
 Optimization
      |
      v
Symbol Collection
      |
      v
Rust Code Generation
      |
      v
Dynamic Value Runtime
      |
      v
    rustc
      |
      v
Native Executable
```

## Runtime

OxidPy uses a dynamic Rust enum to represent supported
Python values.

```rust
enum V {
    None,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    List(...),
    Tuple(...),
    Dict(...),
    Set(...),
    Object(...),
}
```

Mutable collections use shared ownership and interior
mutability.

## Cargo Generation

```bash
python oxidpy.py cargo example.py \
    --name example_app \
    --directory rust_project
```

```bash
cd rust_project

cargo run --release
```

## Testing

```bash
python -m unittest -v test_oxidpy
```

The test suite includes differential tests that execute
both Python and generated Rust programs and compare stdout.

## Benchmark

```bash
python oxidpy.py benchmark examples/demo.py --runs 10
```

Benchmark results include process startup overhead.
Performance improvements are not guaranteed.

## Source Archive

```bash
python oxidpy.py package -o OxidPy-V1.zip
```

## Current Limitations

OxidPy is not a full CPython implementation.

- Integers use signed 64-bit representation.
- Imports and arbitrary external libraries are unsupported.
- Exception handling is not implemented.
- Runtime errors generally produce Rust panics.
- Async functions and generators are unsupported.
- Class inheritance is unsupported.
- Function objects and closures are unsupported.
- Keyword arguments are unsupported.
- Range and several iterator built-ins are materialized.
- Iteration uses snapshots in several cases.
- Collection cycles are not supported reliably.
- Float formatting can differ from Python.
- Some Unicode operations differ from CPython.
- Python annotations are not enforced.
- Full semantic equivalence is not guaranteed.

## Security

OxidPy is not a sandbox.

Run and benchmark commands execute programs.
Only execute source code you trust.

## Roadmap

- Intermediate representation
- Static type specialization
- Borrow and ownership analysis
- Native collection optimization
- Lazy iterator support
- Exception handling
- Multi-file translation
- Selected standard-library modules
- Nested comprehensions
- Language server
- Web playground
- VS Code extension

## Contributing

Contributions are welcome.

Please provide a minimal Python reproduction,
expected output and compiler diagnostics when
reporting a bug.

## License

MIT
