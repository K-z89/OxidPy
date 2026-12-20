import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path

from oxidpy import (
    Compiler,
    CompileError,
    compile_rust,
    generate_cargo,
    graphviz,
    native_name,
    quote,
    transpile,
)


class CompilerTests(unittest.TestCase):

    def test_string_escape(self):
        result = quote('Hello "Rust"')

        self.assertIn('\\"', result)

    def test_unicode(self):
        self.assertIn(
            "سلام",
            transpile('print("سلام")'),
        )

    def test_dynamic_variables(self):
        rust = transpile("""
x = 10
x = "Rust"
x = True
""")

        self.assertIn(
            "V::Bool(true)",
            rust,
        )

    def test_integer_overflow_detection(self):
        with self.assertRaises(CompileError):
            transpile(
                "x = 999999999999999999999999999"
            )

    def test_unsupported_import(self):
        with self.assertRaises(CompileError):
            transpile("import pandas")

    def test_unsupported_lambda(self):
        with self.assertRaises(CompileError):
            transpile("f = lambda x: x + 1")

    def test_unknown_function(self):
        with self.assertRaises(CompileError):
            transpile("missing_function()")

    def test_optimization(self):
        compiler = Compiler()

        rust = compiler.compile(
            "x = 10 * 20 + 30"
        )

        self.assertGreater(
            compiler.optimizations,
            0,
        )

        self.assertIn(
            "V::Int(230_i64)",
            rust,
        )

    def test_graphviz(self):
        result = graphviz("x = 100")

        self.assertIn(
            "digraph OxidPy",
            result,
        )

    def test_cargo_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            rust = transpile("print(42)")

            generate_cargo(
                rust,
                root,
                "example_app",
            )

            self.assertTrue(
                (root / "Cargo.toml").exists()
            )

            self.assertTrue(
                (root / "src" / "main.rs").exists()
            )


@unittest.skipUnless(
    shutil.which("rustc"),
    "Rust compiler is not installed",
)
class DifferentialTests(unittest.TestCase):

    def compare(self, source, stdin=""):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            py = root / "program.py"
            rs = root / "program.rs"
            binary = native_name(rs)

            py.write_text(
                source,
                encoding="utf-8",
            )

            rs.write_text(
                transpile(source),
                encoding="utf-8",
            )

            environment = os.environ.copy()
            environment["PYTHONUTF8"] = "1"

            expected = subprocess.run(
                [sys.executable, str(py)],
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                env=environment,
            )

            self.assertEqual(
                expected.returncode,
                0,
                expected.stderr,
            )

            compile_rust(rs, binary)

            actual = subprocess.run(
                [str(binary)],
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
            )

            self.assertEqual(
                actual.returncode,
                0,
                actual.stderr,
            )

            self.assertEqual(
                expected.stdout,
                actual.stdout,
            )

    def test_arithmetic(self):
        self.compare("""
a = 20
b = 3

print(a + b)
print(a - b)
print(a * b)
print(a // b)
print(a % b)
print(a ** 2)
""")

    def test_negative_arithmetic(self):
        self.compare("""
print(-7 // 3)
print(-7 % 3)
print(7 // -3)
print(7 % -3)
""")

    def test_dynamic_types(self):
        self.compare("""
x = 42
print(x)

x = "Python"
print(x)

x = True
print(x)

x = None
print(x)
""")

    def test_fibonacci(self):
        self.compare("""
def fib(n):
    if n <= 1:
        return n

    return fib(n - 1) + fib(n - 2)


for i in range(12):
    print(fib(i))
""")

    def test_factorial(self):
        self.compare("""
def factorial(n):
    if n <= 1:
        return 1

    return n * factorial(n - 1)


print(factorial(10))
""")

    def test_lists(self):
        self.compare("""
a = [1, "Rust", True, None]

a.append(100)

print(a)
print(a[0])
print(a[-1])
print(len(a))
""")

    def test_list_alias(self):
        self.compare("""
a = [1, 2, 3]
b = a

b.append(4)

print(a)
print(b)
print(a is b)
""")

    def test_slice(self):
        self.compare("""
items = [1, 2, 3, 4, 5]

print(items[::-1])
print(items[1:4])
print(items[-3:])
print(items[::2])
""")

    def test_list_methods(self):
        self.compare("""
a = [5, 1, 3, 5]

a.sort()
print(a)

a.reverse()
print(a)

a.remove(3)
a.insert(0, 99)

print(a)
print(a.count(5))
print(a.index(1))
""")

    def test_list_comprehension(self):
        self.compare("""
items = [
    i * i
    for i in range(10)
    if i % 2 == 0
]

print(items)
""")

    def test_dictionary(self):
        self.compare("""
data = {
    "name": "Astra",
    "age": 20,
    "active": True
}

data["language"] = "Rust"

print(data)
print(data["name"])
print(data.get("missing"))
print(data.get("missing", 100))
""")

    def test_dictionary_iteration(self):
        self.compare("""
data = {
    "Python": 10,
    "Rust": 20
}

for key, value in data.items():
    print(key, value)
""")

    def test_tuple_unpacking(self):
        self.compare("""
a = 10
b = 20

a, b = b, a

print(a)
print(b)

user = ("Ali", 20, True)

name, age, active = user

print(name, age, active)
""")

    def test_set(self):
        self.compare("""
a = {1, 2, 3}
b = {3, 4, 5}

print(sorted(a.union(b)))
print(sorted(a.intersection(b)))
print(sorted(a.difference(b)))
""")

    def test_conditions(self):
        self.compare("""
x = 10

if 0 < x < 20:
    print("inside")
else:
    print("outside")

print("yes" if x == 10 else "no")
""")

    def test_boolean_expressions(self):
        self.compare("""
print(0 or 100)
print("hello" and 42)
print(False or True)
print(not [])
""")

    def test_while(self):
        self.compare("""
i = 0

while i < 20:
    i += 1

    if i == 5:
        continue

    if i == 10:
        break

    print(i)
""")

    def test_negative_range(self):
        self.compare("""
for i in range(10, -5, -2):
    print(i)
""")

    def test_unicode(self):
        self.compare("""
text = "سلام دنیا"

print(text)
print(len(text))
print(text[::-1])
print(text[0])
print(text[-1])
""")

    def test_strings(self):
        self.compare("""
text = " Python,Rust,Go "

text = text.strip()

parts = text.split(",")

print(parts)
print(" -> ".join(parts))
print(text.upper())
print(text.lower())
""")

    def test_classes(self):
        self.compare("""
class User:
    def __init__(self, name, age):
        self.name = name
        self.age = age

    def introduce(self):
        print(f"{self.name}: {self.age}")


user = User("Astra", 20)

user.introduce()

user.age = 21

user.introduce()
""")

    def test_default_arguments(self):
        self.compare("""
def greet(name="World"):
    print(f"Hello {name}")


greet()
greet("Rust")
""")

    def test_input(self):
        self.compare(
            """
name = input("Name: ")
age = int(input("Age: "))

print(f"{name}: {age}")
""",
            "Astra\n20\n",
        )

    def test_zip_enumerate(self):
        self.compare("""
names = ["Ali", "Sara"]
ages = [20, 21]

for name, age in zip(names, ages):
    print(name, age)

for index, name in enumerate(names, 1):
    print(index, name)
""")

    def test_builtins(self):
        self.compare("""
x = [10, 20, 30]

print(min(x))
print(max(x))
print(sum(x))

print(abs(-42))
print(pow(2, 10))

print(all([True, True]))
print(any([False, True]))

print(chr(65))
print(ord("A"))
""")

    def test_global_read(self):
        self.compare("""
value = 42

def show():
    print(value)

show()
""")

    def test_isinstance(self):
        self.compare("""
print(isinstance(10, int))
print(isinstance("Rust", str))
print(isinstance(True, bool))
print(isinstance([], list))
""")


if __name__ == "__main__":
    unittest.main()
