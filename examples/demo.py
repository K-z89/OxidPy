class User:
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
