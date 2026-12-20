#!/usr/bin/env python3

"""
OxidPy V1
Experimental Python to native Rust compiler.

Python 3.10+
Rust 1.77+ recommended.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

from pathlib import Path


PRODUCT = "OxidPy V1"
VERSION = "1.0.0-dev.9"

ROOT = Path(__file__).resolve().parent

RUNTIME = ROOT / "runtime.rs"


BANNER = r"""
   ___       _     _ ____
  / _ \__  _(_) __| |  _ \ _   _
 | | | \ \/ / |/ _` | |_) | | | |
 | |_| |>  <| | (_| |  __/| |_| |
  \___//_/\_\_|\__,_|_|    \__, |
                           |___/

           V1 Native Edition
"""


# ==========================================================
# Diagnostics
# ==========================================================

class CompileError(Exception):

    def __init__(self, message, node=None):
        super().__init__(message)

        self.message = message
        self.line = getattr(node, "lineno", 0)
        self.column = getattr(node, "col_offset", 0)

    def render(self, source, filename):
        result = [
            f"error: {self.message}",
            f" --> {filename}:{self.line}:{self.column + 1}",
        ]

        lines = source.splitlines()

        if 0 < self.line <= len(lines):
            text = lines[self.line - 1]

            prefix = text.encode("utf-8")[:self.column]

            column = len(
                prefix.decode("utf-8", errors="ignore")
            )

            result.extend([
                "     |",
                f"{self.line:4} | {text}",
                "     | " + " " * column + "^",
            ])

        return "\n".join(result)


# ==========================================================
# Rust string escaping
# ==========================================================

def quote(value: str) -> str:
    output = ['"']

    for char in value:
        code = ord(char)

        if char == '"':
            output.append('\\"')

        elif char == "\\":
            output.append("\\\\")

        elif char == "\n":
            output.append("\\n")

        elif char == "\r":
            output.append("\\r")

        elif char == "\t":
            output.append("\\t")

        elif code < 32 or code == 127:
            output.append(f"\\u{{{code:x}}}")

        elif 0xD800 <= code <= 0xDFFF:
            raise CompileError(
                "Unpaired Unicode surrogate"
            )

        else:
            output.append(char)

    output.append('"')

    return "".join(output)


# ==========================================================
# Conservative optimizer
# ==========================================================

class Optimizer(ast.NodeTransformer):

    def __init__(self):
        self.count = 0

    def visit_BinOp(self, node):
        node = self.generic_visit(node)

        if not isinstance(node.left, ast.Constant):
            return node

        if not isinstance(node.right, ast.Constant):
            return node

        a = node.left.value
        b = node.right.value

        if type(a) is not int or type(b) is not int:
            return node

        if not (
            -(2**63) <= a < 2**63
            and -(2**63) <= b < 2**63
        ):
            return node

        try:
            if isinstance(node.op, ast.Add):
                result = a + b

            elif isinstance(node.op, ast.Sub):
                result = a - b

            elif isinstance(node.op, ast.Mult):
                result = a * b

            elif isinstance(node.op, ast.FloorDiv):
                result = a // b

            elif isinstance(node.op, ast.Mod):
                result = a % b

            else:
                return node

        except ArithmeticError:
            return node

        if not -(2**63) <= result < 2**63:
            return node

        self.count += 1

        return ast.copy_location(
            ast.Constant(value=result),
            node,
        )


# ==========================================================
# Compiler
# ==========================================================

class Compiler:

    BINARY = {
        ast.Add: "+",
        ast.Sub: "-",
        ast.Mult: "*",
        ast.Div: "/",
        ast.FloorDiv: "//",
        ast.Mod: "%",
        ast.Pow: "**",
        ast.BitAnd: "&",
        ast.BitOr: "|",
        ast.BitXor: "^",
        ast.LShift: "<<",
        ast.RShift: ">>",
    }

    UNARY = {
        ast.Not: "not",
        ast.USub: "-",
        ast.UAdd: "+",
        ast.Invert: "~",
    }

    COMPARE = {
        ast.Eq: "==",
        ast.NotEq: "!=",
        ast.Lt: "<",
        ast.LtE: "<=",
        ast.Gt: ">",
        ast.GtE: ">=",
        ast.In: "in",
        ast.NotIn: "not in",
        ast.Is: "is",
        ast.IsNot: "is not",
    }

    BUILTINS = {
        "print",
        "input",
        "len",
        "range",
        "str",
        "int",
        "float",
        "bool",
        "list",
        "tuple",
        "dict",
        "set",
        "sum",
        "abs",
        "min",
        "max",
        "sorted",
        "reversed",
        "enumerate",
        "zip",
        "all",
        "any",
        "pow",
        "round",
        "chr",
        "ord",
        "type",
    }

    def __init__(self, optimize=True):
        self.optimize = optimize

        self.functions = {}
        self.classes = {}
        self.methods = {}

        self.lines = []
        self.indent = 0
        self.counter = 0

        self.in_function = False
        self.loop_depth = 0

        self.optimizations = 0

    def error(self, node, message):
        raise CompileError(message, node)

    def temporary(self):
        self.counter += 1
        return f"__tmp_{self.counter}"

    def emit(self, text=""):
        self.lines.append(
            "    " * self.indent + text
        )

    def globals(self):
        return "globals" if self.in_function else "&env"

    def block(self, statements):
        for statement in statements:
            self.statement(statement)

    def register(self, tree):
        for index, node in enumerate(tree.body):
            if isinstance(node, ast.FunctionDef):
                if (
                    node.name in self.functions
                    or node.name in self.classes
                ):
                    self.error(node, "Duplicate definition")

                self.functions[node.name] = (
                    f"py_function_{index}",
                    node,
                )

            elif isinstance(node, ast.ClassDef):
                if (
                    node.name in self.functions
                    or node.name in self.classes
                ):
                    self.error(node, "Duplicate definition")

                if node.bases or node.keywords:
                    self.error(
                        node,
                        "Inheritance is not implemented",
                    )

                if node.decorator_list:
                    self.error(
                        node,
                        "Class decorators are unsupported",
                    )

                self.classes[node.name] = node

                for position, child in enumerate(node.body):
                    if isinstance(child, ast.FunctionDef):
                        if not child.args.args:
                            self.error(
                                child,
                                "Instance methods require self",
                            )

                        key = (node.name, child.name)

                        self.methods[key] = (
                            f"py_method_{index}_{position}",
                            child,
                        )

                    elif isinstance(child, ast.Pass):
                        continue

                    elif (
                        isinstance(child, ast.Expr)
                        and isinstance(child.value, ast.Constant)
                        and isinstance(child.value.value, str)
                    ):
                        continue

                    else:
                        self.error(
                            child,
                            "Unsupported class member",
                        )

    def compile(self, source, filename="<input>"):
        tree = ast.parse(
            source,
            filename=filename,
        )

        if self.optimize:
            optimizer = Optimizer()

            tree = optimizer.visit(tree)

            ast.fix_missing_locations(tree)

            self.optimizations = optimizer.count

        self.register(tree)

        runtime = RUNTIME.read_text(
            encoding="utf-8"
        )

        self.emit("// Generated by OxidPy V1")
        self.emit(f"// Version: {VERSION}")
        self.emit("// Experimental native Rust output")
        self.emit()
        self.emit("#![allow(dead_code)]")
        self.emit("#![allow(unused_variables)]")
        self.emit("#![allow(unused_mut)]")
        self.emit("#![allow(unused_parens)]")
        self.emit("#![allow(unreachable_code)]")
        self.emit()
        self.emit(runtime)
        self.emit()

        for rust_name, node in self.functions.values():
            self.compile_function(rust_name, node)

        for rust_name, node in self.methods.values():
            self.compile_function(rust_name, node)

        self.generate_dispatcher()

        self.in_function = False

        self.emit("fn main() {")
        self.indent += 1

        self.emit("let mut env = Env::new();")

        self.emit(
            'store(&mut env, "__name__", '
            'string("__main__"));'
        )

        for node in tree.body:
            if not isinstance(
                node,
                (ast.FunctionDef, ast.ClassDef),
            ):
                self.statement(node)

        self.indent -= 1
        self.emit("}")

        return "\n".join(self.lines) + "\n"

    # ------------------------------------------------------
    # Functions
    # ------------------------------------------------------

    def compile_function(self, rust_name, node):
        parameters = node.args

        if (
            node.decorator_list
            or parameters.vararg
            or parameters.kwarg
            or parameters.kwonlyargs
            or parameters.posonlyargs
        ):
            self.error(
                node,
                "Unsupported advanced function signature",
            )

        self.in_function = True

        self.emit(
            f"fn {rust_name}("
            "globals: &Env, args: Vec<V>"
            ") -> V {"
        )

        self.indent += 1

        self.emit("let mut env = Env::new();")

        count = len(parameters.args)
        default_count = len(parameters.defaults)
        required = count - default_count

        self.emit(
            f"check_args(&args, {required}, {count});"
        )

        for index, parameter in enumerate(parameters.args):
            name = quote(parameter.arg)

            if index < required:
                value = f"args[{index}].clone()"

            else:
                default_node = parameters.defaults[
                    index - required
                ]

                if not isinstance(default_node, ast.Constant):
                    self.error(
                        default_node,
                        "Only constant default arguments "
                        "are supported",
                    )

                default = self.expression(default_node)

                value = (
                    f"args.get({index}).cloned()"
                    f".unwrap_or_else(|| {default})"
                )

            self.emit(
                f"store(&mut env, {name}, {value});"
            )

        self.block(node.body)

        self.emit("V::None")

        self.indent -= 1

        self.emit("}")
        self.emit()

        self.in_function = False

    def generate_dispatcher(self):
        self.emit(
            "fn call_method("
            "globals: &Env, "
            "object: V, "
            "name: &str, "
            "mut args: Vec<V>"
            ") -> V {"
        )

        self.indent += 1

        self.emit(
            "if let V::Object(class, _) = &object {"
        )

        self.indent += 1

        self.emit("match (class.as_str(), name) {")

        self.indent += 1

        for (class_name, method), (
            rust_name,
            _,
        ) in self.methods.items():
            self.emit(
                f"({quote(class_name)}, {quote(method)}) => {{"
            )

            self.indent += 1

            self.emit(
                "args.insert(0, object.clone());"
            )

            self.emit(
                f"return {rust_name}(globals, args);"
            )

            self.indent -= 1

            self.emit("}")

        self.emit(
            '_ => panic!("AttributeError: {}", name),'
        )

        self.indent -= 1
        self.emit("}")

        self.indent -= 1
        self.emit("}")

        self.emit(
            "collection_method(object, name, args)"
        )

        self.indent -= 1
        self.emit("}")
        self.emit()

    # ------------------------------------------------------
    # Statement dispatcher
    # ------------------------------------------------------

    def statement(self, node):
        method = getattr(
            self,
            f"stmt_{type(node).__name__}",
            None,
        )

        if method is None:
            self.error(
                node,
                f"Unsupported statement: "
                f"{type(node).__name__}",
            )

        method(node)

    def stmt_Pass(self, node):
        self.emit("// pass")

    def stmt_Expr(self, node):
        if (
            isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            return

        self.emit(
            f"let _ = {self.expression(node.value)};"
        )

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            self.emit(
                f"store(&mut env, "
                f"{quote(target.id)}, {value});"
            )

            return

        if isinstance(target, ast.Attribute):
            obj = self.expression(target.value)

            self.emit(
                f"set_attribute("
                f"{obj}, "
                f"{quote(target.attr)}, "
                f"{value});"
            )

            return

        if isinstance(target, ast.Subscript):
            if isinstance(target.slice, ast.Slice):
                self.error(
                    target,
                    "Slice assignment unsupported",
                )

            obj = self.expression(target.value)
            key = self.expression(target.slice)

            self.emit(
                f"set_index({obj}, {key}, {value});"
            )

            return

        if isinstance(target, (ast.Tuple, ast.List)):
            temp = self.temporary()

            self.emit(
                f"let {temp} = values(&({value}));"
            )

            self.emit(
                f'assert!({temp}.len() == '
                f'{len(target.elts)}, '
                '"ValueError: unpacking mismatch");'
            )

            for index, child in enumerate(target.elts):
                self.assign(
                    child,
                    f"{temp}[{index}].clone()",
                )

            return

        self.error(target, "Unsupported assignment target")

    def stmt_Assign(self, node):
        value = self.expression(node.value)

        temp = self.temporary()

        self.emit(f"let {temp} = {value};")

        for target in node.targets:
            self.assign(
                target,
                f"{temp}.clone()",
            )

    def stmt_AnnAssign(self, node):
        if node.value is None:
            return

        temp = self.temporary()

        self.emit(
            f"let {temp} = "
            f"{self.expression(node.value)};"
        )

        self.assign(node.target, temp)

    def stmt_AugAssign(self, node):
        if not isinstance(node.target, ast.Name):
            self.error(
                node,
                "Augmented assignment currently "
                "requires a variable",
            )

        operator = self.BINARY.get(type(node.op))

        if operator is None:
            self.error(node, "Unknown assignment operator")

        left = self.expression(node.target)
        right = self.expression(node.value)

        temp = self.temporary()

        self.emit(
            f"let {temp} = binary("
            f"{quote(operator)}, {left}, {right});"
        )

        self.assign(node.target, temp)

    def stmt_Return(self, node):
        if not self.in_function:
            self.error(node, "Return outside function")

        value = (
            self.expression(node.value)
            if node.value is not None
            else "V::None"
        )

        self.emit(f"return {value};")

    def stmt_If(self, node):
        condition = self.expression(node.test)

        self.emit(f"if truth(&({condition})) {{")

        self.indent += 1
        self.block(node.body)
        self.indent -= 1

        if node.orelse:
            self.emit("} else {")

            self.indent += 1
            self.block(node.orelse)
            self.indent -= 1

        self.emit("}")

    def stmt_While(self, node):
        if node.orelse:
            self.error(node, "while-else unsupported")

        condition = self.expression(node.test)

        self.emit(
            f"while truth(&({condition})) {{"
        )

        self.loop_depth += 1
        self.indent += 1

        self.block(node.body)

        self.indent -= 1
        self.loop_depth -= 1

        self.emit("}")

    def stmt_For(self, node):
        if node.orelse:
            self.error(node, "for-else unsupported")

        collection = self.expression(node.iter)

        temp = self.temporary()

        self.emit(
            f"for {temp} in values(&({collection})) {{"
        )

        self.indent += 1
        self.loop_depth += 1

        self.assign(node.target, temp)

        self.block(node.body)

        self.loop_depth -= 1
        self.indent -= 1

        self.emit("}")

    def stmt_Continue(self, node):
        if not self.loop_depth:
            self.error(node, "Continue outside loop")

        self.emit("continue;")

    def stmt_Break(self, node):
        if not self.loop_depth:
            self.error(node, "Break outside loop")

        self.emit("break;")

    def stmt_Assert(self, node):
        condition = self.expression(node.test)

        message = (
            self.expression(node.msg)
            if node.msg is not None
            else 'string("AssertionError")'
        )

        self.emit(
            f'assert!(truth(&({condition})), '
            f'"{{}}", display(&({message})));'
        )

    # ------------------------------------------------------
    # Expression dispatcher
    # ------------------------------------------------------

    def expression(self, node):
        method = getattr(
            self,
            f"expr_{type(node).__name__}",
            None,
        )

        if method is None:
            self.error(
                node,
                f"Unsupported expression: "
                f"{type(node).__name__}",
            )

        return method(node)

    def expr_Constant(self, node):
        value = node.value

        if value is None:
            return "V::None"

        if type(value) is bool:
            return (
                "V::Bool(true)"
                if value
                else "V::Bool(false)"
            )

        if type(value) is int:
            if not -(2**63) <= value < 2**63:
                self.error(
                    node,
                    "Integer outside i64 range",
                )

            if value == -(2**63):
                return "V::Int(i64::MIN)"

            return f"V::Int({value}_i64)"

        if type(value) is float:
            if value == float("inf"):
                return "V::Float(f64::INFINITY)"

            if value == float("-inf"):
                return "V::Float(f64::NEG_INFINITY)"

            return f"V::Float({value!r}_f64)"

        if type(value) is str:
            return f"string({quote(value)})"

        self.error(node, "Unsupported constant")

    def expr_Name(self, node):
        return (
            f"load(&env, {self.globals()}, "
            f"{quote(node.id)})"
        )

    def vector(self, nodes):
        return (
            "vec!["
            + ", ".join(
                self.expression(item)
                for item in nodes
            )
            + "]"
        )

    def expr_List(self, node):
        return f"list({self.vector(node.elts)})"

    def expr_Tuple(self, node):
        return f"V::Tuple({self.vector(node.elts)})"

    def expr_Set(self, node):
        return f"make_set({self.vector(node.elts)})"

    def expr_Dict(self, node):
        entries = []

        for key, value in zip(
            node.keys,
            node.values,
        ):
            if key is None:
                self.error(
                    node,
                    "Dictionary unpacking unsupported",
                )

            entries.append(
                f"({self.expression(key)}, "
                f"{self.expression(value)})"
            )

        return (
            "dictionary(vec!["
            + ", ".join(entries)
            + "])"
        )

    def expr_Attribute(self, node):
        value = self.expression(node.value)

        return (
            f"get_attribute("
            f"{value}, {quote(node.attr)})"
        )

    def slice_component(self, node):
        if node is None:
            return "None"

        if (
            isinstance(node, ast.Constant)
            and node.value is None
        ):
            return "None"

        value = self.expression(node)

        return f"Some(index_integer(&({value})))"

    def expr_Subscript(self, node):
        value = self.expression(node.value)

        if isinstance(node.slice, ast.Slice):
            start = self.slice_component(node.slice.lower)
            stop = self.slice_component(node.slice.upper)
            step = self.slice_component(node.slice.step)

            return (
                f"slice({value}, "
                f"{start}, {stop}, {step})"
            )

        index = self.expression(node.slice)

        return f"get_index({value}, {index})"

    def expr_BinOp(self, node):
        operator = self.BINARY.get(type(node.op))

        if operator is None:
            self.error(
                node,
                "Unsupported binary operator",
            )

        left = self.expression(node.left)
        right = self.expression(node.right)

        return (
            f"binary({quote(operator)}, "
            f"{left}, {right})"
        )

    def expr_UnaryOp(self, node):
        if (
            isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int
            and node.operand.value == 2**63
        ):
            return "V::Int(i64::MIN)"

        operator = self.UNARY.get(type(node.op))

        if operator is None:
            self.error(
                node,
                "Unsupported unary operator",
            )

        value = self.expression(node.operand)

        return f"unary({quote(operator)}, {value})"

    def expr_BoolOp(self, node):
        result = self.expression(node.values[-1])

        for child in reversed(node.values[:-1]):
            first = self.expression(child)

            temp = self.temporary()

            if isinstance(node.op, ast.And):
                result = (
                    "{ "
                    f"let {temp} = {first}; "
                    f"if truth(&{temp}) "
                    f"{{ {result} }} "
                    f"else {{ {temp} }} "
                    "}"
                )

            else:
                result = (
                    "{ "
                    f"let {temp} = {first}; "
                    f"if truth(&{temp}) "
                    f"{{ {temp} }} "
                    f"else {{ {result} }} "
                    "}"
                )

        return result

    def expr_Compare(self, node):
        first = self.expression(node.left)

        left = self.temporary()

        fragments = [
            "{",
            f"let mut {left} = {first};",
        ]

        success = self.temporary()

        fragments.append(
            f"let mut {success} = true;"
        )

        for operation, target in zip(
            node.ops,
            node.comparators,
        ):
            operator = self.COMPARE.get(type(operation))

            if operator is None:
                self.error(
                    node,
                    "Unknown comparison",
                )

            right = self.temporary()

            expression = self.expression(target)

            fragments.extend([
                f"if {success} {{",
                f"let {right} = {expression};",
                f"{success} = compare("
                f"{quote(operator)}, "
                f"&{left}, &{right});",
                f"{left} = {right};",
                "}",
            ])

        fragments.extend([
            f"V::Bool({success})",
            "}",
        ])

        return " ".join(fragments)

    def expr_IfExp(self, node):
        condition = self.expression(node.test)
        yes = self.expression(node.body)
        no = self.expression(node.orelse)

        return (
            f"(if truth(&({condition})) "
            f"{{ {yes} }} else {{ {no} }})"
        )

    def expr_JoinedStr(self, node):
        parts = []

        for child in node.values:
            if isinstance(child, ast.Constant):
                parts.append(
                    f"String::from({quote(child.value)})"
                )

            elif isinstance(child, ast.FormattedValue):
                if child.format_spec is not None:
                    self.error(
                        child,
                        "Format specifications unsupported",
                    )

                value = self.expression(child.value)

                if child.conversion == 114:
                    parts.append(
                        f"repr(&({value}))"
                    )

                elif child.conversion in (-1, 115):
                    parts.append(
                        f"display(&({value}))"
                    )

                else:
                    self.error(
                        child,
                        "Unsupported f-string conversion",
                    )

            else:
                self.error(
                    child,
                    "Unsupported f-string expression",
                )

        if not parts:
            return 'string("")'

        return (
            "V::Str(vec!["
            + ", ".join(parts)
            + "].concat())"
        )

    def expr_ListComp(self, node):
        if len(node.generators) != 1:
            self.error(
                node,
                "Only one comprehension generator supported",
            )

        generator = node.generators[0]

        if generator.is_async:
            self.error(
                node,
                "Async comprehensions unsupported",
            )

        if not isinstance(generator.target, ast.Name):
            self.error(
                node,
                "Expected a variable comprehension target",
            )

        iterable = self.expression(generator.iter)

        target = quote(generator.target.id)

        item = self.temporary()
        results = self.temporary()
        collection = self.temporary()

        conditions = [
            f"truth(&({self.expression(condition)}))"
            for condition in generator.ifs
        ]

        condition = (
            " && ".join(conditions)
            if conditions
            else "true"
        )

        value = self.expression(node.elt)

        return (
            "{ "
            f"let {collection} = values(&({iterable})); "
            "let mut env = env.clone(); "
            f"let mut {results}: Vec<V> = Vec::new(); "
            f"for {item} in {collection} {{ "
            f"store(&mut env, {target}, {item}); "
            f"if {condition} {{ "
            f"{results}.push({value}); "
            "} "
            "} "
            f"list({results}) "
            "}"
        )

    def expr_Call(self, node):
        if node.keywords:
            self.error(
                node,
                "Keyword arguments unsupported",
            )

        if isinstance(node.func, ast.Attribute):
            obj = self.expression(node.func.value)

            args = self.vector(node.args)

            return (
                f"call_method("
                f"{self.globals()}, "
                f"{obj}, "
                f"{quote(node.func.attr)}, "
                f"{args})"
            )

        if not isinstance(node.func, ast.Name):
            self.error(
                node,
                "Dynamic calls unsupported",
            )

        name = node.func.id

        if name == "isinstance" and name not in self.functions:
            if (
                len(node.args) != 2
                or not isinstance(node.args[1], ast.Name)
            ):
                self.error(
                    node,
                    "isinstance expects a named type",
                )

            value = self.expression(node.args[0])
            expected = node.args[1].id

            temp = self.temporary()

            extra = (
                f' || {temp} == "bool"'
                if expected == "int"
                else ""
            )

            return (
                "{ "
                f"let {temp} = typename(&({value})); "
                f"V::Bool({temp} == {quote(expected)}"
                f"{extra}) "
                "}"
            )

        arguments = self.vector(node.args)

        if name in self.functions:
            rust_name, _ = self.functions[name]

            return (
                f"{rust_name}("
                f"{self.globals()}, {arguments})"
            )

        if name in self.classes:
            obj = self.temporary()

            initializer = self.methods.get(
                (name, "__init__")
            )

            fragments = [
                "{",
                f"let {obj} = V::Object(",
                f"{quote(name)}.to_string(),",
                "shared(Env::new()));",
            ]

            if initializer:
                rust_name, _ = initializer

                args = self.temporary()

                fragments.extend([
                    f"let mut {args}: Vec<V> = {arguments};",
                    f"{args}.insert(0, {obj}.clone());",
                    f"let _ = {rust_name}("
                    f"{self.globals()}, {args});",
                ])

            elif node.args:
                self.error(
                    node,
                    "Class has no constructor",
                )

            fragments.extend([
                obj,
                "}",
            ])

            return " ".join(fragments)

        if name in self.BUILTINS:
            return (
                f"builtin("
                f"{quote(name)}, {arguments})"
            )

        self.error(
            node,
            f"Unknown function '{name}'",
        )


# ==========================================================
# Public API
# ==========================================================

def transpile(
    source: str,
    filename: str = "<input>",
    optimize: bool = True,
) -> str:
    return Compiler(
        optimize=optimize
    ).compile(
        source,
        filename,
    )


# ==========================================================
# Rust compiler integration
# ==========================================================

def compile_rust(
    source: Path,
    output: Path,
    release=False,
):
    rustc = shutil.which("rustc")

    if not rustc:
        raise RuntimeError(
            "rustc not found. Install Rust first."
        )

    command = [
        rustc,
        "--edition=2021",
        "--crate-name",
        "oxidpy_generated",
        str(source.resolve()),
        "-o",
        str(output.resolve()),
        "-C",
        "overflow-checks=yes",
    ]

    if release:
        command.extend([
            "-C",
            "opt-level=3",
        ])

    subprocess.run(command, check=True)


def format_rust(path: Path):
    formatter = shutil.which("rustfmt")

    if not formatter:
        raise RuntimeError(
            "rustfmt not installed"
        )

    subprocess.run(
        [
            formatter,
            "--edition",
            "2021",
            str(path.resolve()),
        ],
        check=True,
    )


def native_name(source: Path):
    return source.with_suffix(
        ".exe" if os.name == "nt" else ".bin"
    )


# ==========================================================
# Cargo project generator
# ==========================================================

def generate_cargo(
    rust: str,
    directory: Path,
    name: str,
):
    if not re.fullmatch(
        r"[a-z][a-z0-9_]{0,63}",
        name,
    ):
        raise ValueError(
            "Invalid Cargo project name"
        )

    if directory.exists() and any(directory.iterdir()):
        raise ValueError(
            "Cargo destination must be empty"
        )

    src = directory / "src"

    src.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = f"""[package]
name = "{name}"
version = "1.0.0"
edition = "2021"
publish = false

[dependencies]

[profile.dev]
overflow-checks = true

[profile.release]
opt-level = 3
lto = "thin"
overflow-checks = true
strip = true
"""

    (directory / "Cargo.toml").write_text(
        manifest,
        encoding="utf-8",
    )

    (src / "main.rs").write_text(
        rust,
        encoding="utf-8",
    )

    (directory / ".gitignore").write_text(
        "/target/\n",
        encoding="utf-8",
    )

    (directory / "README.md").write_text(
        f"# {name}\n\n"
        "Generated using OxidPy V1.\n\n"
        "```bash\n"
        "cargo run --release\n"
        "```\n",
        encoding="utf-8",
    )


# ==========================================================
# AST Graphviz visualization
# ==========================================================

def graphviz(source):
    tree = ast.parse(source)

    lines = [
        "digraph OxidPy {",
        'graph [bgcolor="#0f172a"];',
        'node [shape=box, style="rounded,filled",',
        'fontname="Consolas", fontcolor="white",',
        'fillcolor="#334155"];',
        'edge [color="#94a3b8"];',
    ]

    counter = 0

    def visit(node, parent=None):
        nonlocal counter

        current = counter
        counter += 1

        label = type(node).__name__

        color = "#334155"

        if isinstance(node, ast.Name):
            label += "\n" + node.id
            color = "#0284c7"

        elif isinstance(node, ast.Constant):
            label += "\n" + repr(node.value)[:60]
            color = "#ca8a04"

        elif isinstance(node, ast.FunctionDef):
            label += "\n" + node.name
            color = "#7c3aed"

        elif isinstance(node, ast.ClassDef):
            label += "\n" + node.name
            color = "#db2777"

        elif isinstance(node, ast.Call):
            color = "#059669"

        label = json.dumps(
            label,
            ensure_ascii=False,
        )

        lines.append(
            f'n{current} [label={label}, '
            f'fillcolor="{color}"];'
        )

        if parent is not None:
            lines.append(
                f"n{parent} -> n{current};"
            )

        for child in ast.iter_child_nodes(node):
            visit(child, current)

    visit(tree)

    lines.append("}")

    return "\n".join(lines)


# ==========================================================
# Benchmark
# ==========================================================

def benchmark(path, runs=5, stdin=""):
    if not 1 <= runs <= 100:
        raise ValueError(
            "Runs must be between 1 and 100"
        )

    source = path.read_text(
        encoding="utf-8"
    )

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        rs = root / "benchmark.rs"
        binary = native_name(rs)

        start = time.perf_counter()

        rust = transpile(source, str(path))

        translation_ms = (
            time.perf_counter() - start
        ) * 1000

        rs.write_text(
            rust,
            encoding="utf-8",
        )

        start = time.perf_counter()

        compile_rust(
            rs,
            binary,
            release=True,
        )

        compilation_ms = (
            time.perf_counter() - start
        ) * 1000

        commands = {
            "python": [
                sys.executable,
                str(path.resolve()),
            ],
            "rust": [
                str(binary.resolve()),
            ],
        }

        times = {
            "python": [],
            "rust": [],
        }

        expected = None

        for iteration in range(runs):
            order = (
                ["python", "rust"]
                if iteration % 2 == 0
                else ["rust", "python"]
            )

            for language in order:
                start = time.perf_counter_ns()

                result = subprocess.run(
                    commands[language],
                    input=stdin,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                    check=True,
                )

                elapsed = (
                    time.perf_counter_ns() - start
                ) / 1_000_000

                if expected is None:
                    expected = result.stdout

                elif expected != result.stdout:
                    raise RuntimeError(
                        "Outputs differ or are non-deterministic"
                    )

                times[language].append(elapsed)

        python_ms = statistics.median(times["python"])
        rust_ms = statistics.median(times["rust"])

        return {
            "runs": runs,
            "translation_ms": round(
                translation_ms,
                4,
            ),
            "compilation_ms": round(
                compilation_ms,
                4,
            ),
            "python_median_ms": round(
                python_ms,
                4,
            ),
            "rust_median_ms": round(
                rust_ms,
                4,
            ),
            "speed_ratio": round(
                python_ms / rust_ms,
                3,
            ),
            "binary_bytes": binary.stat().st_size,
            "outputs_match": True,
        }


# ==========================================================
# Project utilities
# ==========================================================

DEMO = '''class User:
    def __init__(self, name, age):
        self.name = name
        self.age = age

    def introduce(self):
        print(f"My name is {self.name}")
        print(f"I am {self.age} years old")


def square(x):
    return x * x


user = User("Astra", 20)

user.introduce()

numbers = [
    square(x)
    for x in range(10)
    if x % 2 == 0
]

print("Numbers:", numbers)
print("Sum:", sum(numbers))
print("Reverse:", numbers[::-1])

languages = {
    "Python": 90,
    "Rust": 100,
    "Go": 80
}

for name, score in languages.items():
    print(f"{name}: {score}")

print("Hello from OxidPy V1!")
'''


def initialize_project(directory):
    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    examples = directory / "examples"

    examples.mkdir(
        parents=True,
        exist_ok=True,
    )

    files = {
        examples / "demo.py": DEMO,

        directory / ".gitignore": (
            "__pycache__/\n"
            "*.pyc\n"
            "*.exe\n"
            "*.bin\n"
            "target/\n"
            "build/\n"
            "dist/\n"
            ".venv/\n"
            "examples/*.rs\n"
            "*.zip\n"
        ),
    }

    for target, content in files.items():
        if not target.exists():
            target.write_text(
                content,
                encoding="utf-8",
            )

            print(f"Created: {target}")


def package_project(output):
    allowed = [
        "oxidpy.py",
        "runtime.rs",
        "test_oxidpy.py",
        "README.md",
        "LICENSE",
        "pyproject.toml",
        ".gitignore",
        "examples/demo.py",
        ".github/workflows/ci.yml",
    ]

    output = output.resolve()

    if output.suffix.lower() != ".zip":
        raise ValueError(
            "Archive must have a .zip extension"
        )

    output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    missing = [
        filename
        for filename in allowed
        if not (ROOT / filename).is_file()
    ]

    if missing:
        raise FileNotFoundError(
            "Missing project files: "
            + ", ".join(missing)
        )

    with zipfile.ZipFile(
        output,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for filename in allowed:
            path = ROOT / filename

            archive.write(
                path,
                arcname=f"OxidPy-V1/{filename}",
            )

    print(f"ZIP created: {output}")

    print(
        f"Size: {output.stat().st_size / 1024:.2f} KB"
    )


def doctor():
    print(BANNER)

    print(f"Product: {PRODUCT}")
    print(f"Version: {VERSION}")
    print(f"Python: {sys.version.split()[0]}")
    print()

    for executable in (
        "rustc",
        "cargo",
        "rustfmt",
        "dot",
    ):
        location = shutil.which(executable)

        status = (
            location
            if location
            else "Not installed"
        )

        print(f"{executable:<12} {status}")

    print()

    print(
        "Runtime:",
        "Found" if RUNTIME.is_file() else "Missing",
    )


# ==========================================================
# CLI
# ==========================================================

def create_parser():
    parser = argparse.ArgumentParser(
        prog="oxidpy",
        description="OxidPy V1 Python to Rust compiler",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"{PRODUCT} {VERSION}",
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    commands.add_parser("doctor")
    commands.add_parser("init")

    package = commands.add_parser("package")

    package.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("OxidPy-V1.zip"),
    )

    for name in (
        "convert",
        "build",
        "run",
        "check",
        "cargo",
        "benchmark",
        "ast",
        "graph",
    ):
        command = commands.add_parser(name)

        command.add_argument(
            "source",
            type=Path,
        )

        if name in (
            "convert",
            "build",
            "run",
            "graph",
        ):
            command.add_argument(
                "-o",
                "--output",
                type=Path,
            )

        if name in (
            "convert",
            "build",
            "run",
            "check",
            "cargo",
        ):
            command.add_argument(
                "--no-optimize",
                action="store_true",
            )

        if name in (
            "convert",
            "build",
            "run",
        ):
            command.add_argument(
                "--format",
                action="store_true",
            )

            command.add_argument(
                "--stats",
                action="store_true",
            )

        if name in ("build", "run"):
            command.add_argument(
                "--release",
                action="store_true",
            )

        if name == "cargo":
            command.add_argument(
                "--name",
                default="oxidpy_app",
            )

            command.add_argument(
                "--directory",
                type=Path,
                default=Path("rust_project"),
            )

        if name == "benchmark":
            command.add_argument(
                "--runs",
                type=int,
                default=5,
            )

            command.add_argument(
                "--stdin",
                default="",
            )

    return parser


def main():
    args = create_parser().parse_args()

    source = ""

    try:
        if args.command == "doctor":
            doctor()

            return 0

        if args.command == "init":
            initialize_project(ROOT)

            return 0

        if args.command == "package":
            package_project(args.output)

            return 0

        source = args.source.read_text(
            encoding="utf-8"
        )

        if args.command == "ast":
            print(
                ast.dump(
                    ast.parse(source),
                    indent=4,
                )
            )

            return 0

        if args.command == "graph":
            output = (
                args.output
                or args.source.with_suffix(".dot")
            )

            if output.suffix != ".dot":
                raise ValueError(
                    "Graph output must be a .dot file"
                )

            if output.resolve() == args.source.resolve():
                raise ValueError(
                    "Cannot overwrite input"
                )

            output.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            output.write_text(
                graphviz(source),
                encoding="utf-8",
            )

            print(f"Graph generated: {output}")

            return 0

        if args.command == "benchmark":
            result = benchmark(
                args.source,
                args.runs,
                args.stdin,
            )

            print(
                json.dumps(
                    result,
                    indent=4,
                )
            )

            return 0

        start = time.perf_counter()

        compiler = Compiler(
            optimize=not args.no_optimize
        )

        rust = compiler.compile(
            source,
            str(args.source),
        )

        elapsed = (
            time.perf_counter() - start
        ) * 1000

        if args.command == "cargo":
            generate_cargo(
                rust,
                args.directory,
                args.name,
            )

            print(
                f"Cargo project generated: "
                f"{args.directory}"
            )

            return 0

        if args.command == "check":
            with tempfile.TemporaryDirectory() as temp:
                rs = Path(temp) / "check.rs"

                rs.write_text(
                    rust,
                    encoding="utf-8",
                )

                compile_rust(
                    rs,
                    native_name(rs),
                )

            print("Translation and compilation succeeded")

            return 0

        output = (
            args.output
            or args.source.with_suffix(".rs")
        )

        if output.suffix != ".rs":
            raise ValueError(
                "Rust output must use .rs extension"
            )

        if output.resolve() == args.source.resolve():
            raise ValueError(
                "Output cannot overwrite source"
            )

        if output.resolve() == RUNTIME.resolve():
            raise ValueError(
                "Output cannot overwrite runtime.rs"
            )

        output.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        output.write_text(
            rust,
            encoding="utf-8",
        )

        if args.format:
            format_rust(output)

        print(
            f"Generated: {output}",
            file=sys.stderr,
        )

        if args.stats:
            print(
                f"Python lines: {len(source.splitlines())}",
                file=sys.stderr,
            )

            print(
                f"Rust lines: {len(rust.splitlines())}",
                file=sys.stderr,
            )

            print(
                f"Optimizations: {compiler.optimizations}",
                file=sys.stderr,
            )

            print(
                f"Translation: {elapsed:.3f} ms",
                file=sys.stderr,
            )

        if args.command in ("build", "run"):
            binary = native_name(output)

            if binary.resolve() == args.source.resolve():
                raise ValueError(
                    "Binary cannot overwrite input"
                )

            compile_rust(
                output,
                binary,
                release=args.release,
            )

            print(
                f"Compiled: {binary}",
                file=sys.stderr,
            )

            if args.command == "run":
                return subprocess.run(
                    [str(binary.resolve())]
                ).returncode

        return 0

    except CompileError as error:
        print(
            error.render(
                source,
                str(getattr(args, "source", "<input>")),
            ),
            file=sys.stderr,
        )

        return 1

    except (
        OSError,
        SyntaxError,
        ValueError,
        RuntimeError,
        UnicodeError,
        subprocess.SubprocessError,
    ) as error:
        print(
            f"error: {error}",
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
