# 🤝 Contributing to OxidPy

OxidPy is an experimental Python-to-Rust compiler. 🦀

## Development

- Python 3.10+ for the compiler, Rust 1.77+ for generated code.
- Run tests: `python -m unittest -v test_oxidpy`
- Differential tests execute both Python and generated Rust and compare
  stdout — new features should add one.
- Bug reports: include a minimal Python reproduction, the expected output,
  and the compiler diagnostics.
