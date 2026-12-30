# 🏗️ Architecture

```
Python source → AST → optimization → symbol collection
             → Rust code generation → dynamic value runtime → rustc
```

- Parsing uses Python's built-in `ast` module.
- Constant folding is conservative: only obviously-safe expressions fold.
- Generated Rust uses a dynamic `V` enum (None/Bool/Int/Float/Str/List/
  Tuple/Dict/Set/Object) with shared ownership for mutable collections.
- No embedded CPython: generated programs are standalone Rust.
