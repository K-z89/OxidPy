use std::cell::RefCell;
use std::collections::HashMap;
use std::io::{self, Write};
use std::rc::Rc;

type Shared<T> = Rc<RefCell<T>>;
type Env = HashMap<String, V>;

#[derive(Clone, Debug)]
enum V {
    None,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    List(Shared<Vec<V>>),
    Tuple(Vec<V>),
    Dict(Shared<Vec<(V, V)>>),
    Set(Shared<Vec<V>>),
    Object(String, Shared<Env>),
}

fn shared<T>(value: T) -> Shared<T> {
    Rc::new(RefCell::new(value))
}

fn list(values: Vec<V>) -> V {
    V::List(shared(values))
}

fn string(value: &str) -> V {
    V::Str(value.to_string())
}

fn dictionary(values: Vec<(V, V)>) -> V {
    let result = V::Dict(shared(Vec::new()));

    for (key, value) in values {
        set_index(result.clone(), key, value);
    }

    result
}

fn make_set(values: Vec<V>) -> V {
    let mut result: Vec<V> = Vec::new();

    for value in values {
        if !result.iter().any(|item| equal(item, &value)) {
            result.push(value);
        }
    }

    V::Set(shared(result))
}

fn load(env: &Env, globals: &Env, name: &str) -> V {
    env.get(name)
        .or_else(|| globals.get(name))
        .cloned()
        .unwrap_or_else(|| panic!("NameError: {}", name))
}

fn store(env: &mut Env, name: &str, value: V) {
    env.insert(name.to_string(), value);
}

fn typename(value: &V) -> String {
    match value {
        V::None => "NoneType".to_string(),
        V::Bool(_) => "bool".to_string(),
        V::Int(_) => "int".to_string(),
        V::Float(_) => "float".to_string(),
        V::Str(_) => "str".to_string(),
        V::List(_) => "list".to_string(),
        V::Tuple(_) => "tuple".to_string(),
        V::Dict(_) => "dict".to_string(),
        V::Set(_) => "set".to_string(),
        V::Object(name, _) => name.clone(),
    }
}

fn truth(value: &V) -> bool {
    match value {
        V::None => false,
        V::Bool(v) => *v,
        V::Int(v) => *v != 0,
        V::Float(v) => *v != 0.0,
        V::Str(v) => !v.is_empty(),
        V::List(v) => !v.borrow().is_empty(),
        V::Tuple(v) => !v.is_empty(),
        V::Dict(v) => !v.borrow().is_empty(),
        V::Set(v) => !v.borrow().is_empty(),
        V::Object(_, _) => true,
    }
}

fn integer(value: &V) -> i64 {
    match value {
        V::Int(v) => *v,
        V::Bool(v) => if *v { 1 } else { 0 },
        V::Float(v) => {
            if !v.is_finite()
                || *v >= 9223372036854775808.0
                || *v < -9223372036854775808.0
            {
                panic!("OverflowError: invalid integer conversion");
            }

            *v as i64
        }
        V::Str(v) => v.trim()
            .parse::<i64>()
            .expect("ValueError: invalid integer"),
        _ => panic!("TypeError: expected integer"),
    }
}

fn index_integer(value: &V) -> i64 {
    match value {
        V::Int(v) => *v,
        V::Bool(v) => if *v { 1 } else { 0 },
        _ => panic!("TypeError: integer index required"),
    }
}

fn number(value: &V) -> f64 {
    match value {
        V::Int(v) => *v as f64,
        V::Float(v) => *v,
        V::Bool(v) => if *v { 1.0 } else { 0.0 },
        _ => panic!("TypeError: expected a number"),
    }
}

fn as_float(value: &V) -> f64 {
    match value {
        V::Str(v) => v.trim()
            .parse::<f64>()
            .expect("ValueError: invalid float"),
        _ => number(value),
    }
}

fn numeric(value: &V) -> bool {
    matches!(
        value,
        V::Int(_) | V::Float(_) | V::Bool(_)
    )
}

fn integral(value: &V) -> bool {
    matches!(value, V::Int(_) | V::Bool(_))
}

fn as_string(value: &V) -> String {
    match value {
        V::Str(text) => text.clone(),
        _ => panic!("TypeError: expected string"),
    }
}

fn repr(value: &V) -> String {
    match value {
        V::Str(text) => {
            let escaped = text
                .replace('\\', "\\\\")
                .replace('\'', "\\'")
                .replace('\n', "\\n")
                .replace('\r', "\\r")
                .replace('\t', "\\t");

            format!("'{}'", escaped)
        }
        _ => display(value),
    }
}

fn display(value: &V) -> String {
    match value {
        V::None => "None".to_string(),

        V::Bool(true) => "True".to_string(),

        V::Bool(false) => "False".to_string(),

        V::Int(v) => v.to_string(),

        V::Float(v) => {
            if v.is_nan() {
                return "nan".to_string();
            }

            if v.is_infinite() {
                return if v.is_sign_negative() {
                    "-inf".to_string()
                } else {
                    "inf".to_string()
                };
            }

            let mut text = v.to_string();

            if !text.contains('.')
                && !text.contains('e')
                && !text.contains('E')
            {
                text.push_str(".0");
            }

            text
        }

        V::Str(v) => v.clone(),

        V::List(values) => {
            let parts: Vec<String> = values
                .borrow()
                .iter()
                .map(repr)
                .collect();

            format!("[{}]", parts.join(", "))
        }

        V::Tuple(values) => {
            let parts: Vec<String> = values
                .iter()
                .map(repr)
                .collect();

            if values.len() == 1 {
                format!("({},)", parts[0])
            } else {
                format!("({})", parts.join(", "))
            }
        }

        V::Dict(entries) => {
            let parts: Vec<String> = entries
                .borrow()
                .iter()
                .map(|(key, value)| {
                    format!("{}: {}", repr(key), repr(value))
                })
                .collect();

            format!("{{{}}}", parts.join(", "))
        }

        V::Set(values) => {
            if values.borrow().is_empty() {
                return "set()".to_string();
            }

            let parts: Vec<String> = values
                .borrow()
                .iter()
                .map(repr)
                .collect();

            format!("{{{}}}", parts.join(", "))
        }

        V::Object(name, _) => {
            format!("<{} object>", name)
        }
    }
}

fn equal(left: &V, right: &V) -> bool {
    if integral(left) && integral(right) {
        return integer(left) == integer(right);
    }

    if numeric(left) && numeric(right) {
        return number(left) == number(right);
    }

    match (left, right) {
        (V::None, V::None) => true,

        (V::Str(a), V::Str(b)) => a == b,

        (V::List(a), V::List(b)) => {
            if Rc::ptr_eq(a, b) {
                return true;
            }

            let first = a.borrow();
            let second = b.borrow();

            first.len() == second.len()
                && first.iter()
                    .zip(second.iter())
                    .all(|(x, y)| equal(x, y))
        }

        (V::Tuple(a), V::Tuple(b)) => {
            a.len() == b.len()
                && a.iter()
                    .zip(b.iter())
                    .all(|(x, y)| equal(x, y))
        }

        (V::Dict(a), V::Dict(b)) => {
            if Rc::ptr_eq(a, b) {
                return true;
            }

            let first = a.borrow();
            let second = b.borrow();

            first.len() == second.len()
                && first.iter().all(|(key, value)| {
                    second.iter().any(|(k, v)| {
                        equal(key, k) && equal(value, v)
                    })
                })
        }

        (V::Set(a), V::Set(b)) => {
            let first = a.borrow();
            let second = b.borrow();

            first.len() == second.len()
                && first.iter().all(|item| {
                    second.iter().any(|v| equal(item, v))
                })
        }

        (V::Object(_, a), V::Object(_, b)) => {
            Rc::ptr_eq(a, b)
        }

        _ => false,
    }
}

fn identity(left: &V, right: &V) -> bool {
    match (left, right) {
        (V::None, V::None) => true,
        (V::Bool(a), V::Bool(b)) => a == b,
        (V::List(a), V::List(b)) => Rc::ptr_eq(a, b),
        (V::Set(a), V::Set(b)) => Rc::ptr_eq(a, b),
        (V::Dict(a), V::Dict(b)) => Rc::ptr_eq(a, b),
        (V::Object(_, a), V::Object(_, b)) => {
            Rc::ptr_eq(a, b)
        }
        _ => false,
    }
}

fn less(left: &V, right: &V) -> bool {
    if integral(left) && integral(right) {
        return integer(left) < integer(right);
    }

    if numeric(left) && numeric(right) {
        return number(left) < number(right);
    }

    match (left, right) {
        (V::Str(a), V::Str(b)) => a < b,
        _ => panic!("TypeError: incompatible comparison"),
    }
}

fn values(value: &V) -> Vec<V> {
    match value {
        V::List(items) => items.borrow().clone(),

        V::Tuple(items) => items.clone(),

        V::Set(items) => items.borrow().clone(),

        V::Dict(entries) => entries
            .borrow()
            .iter()
            .map(|(key, _)| key.clone())
            .collect(),

        V::Str(text) => text
            .chars()
            .map(|item| V::Str(item.to_string()))
            .collect(),

        _ => panic!("TypeError: object is not iterable"),
    }
}

fn length(value: &V) -> i64 {
    match value {
        V::Str(v) => v.chars().count() as i64,
        V::List(v) => v.borrow().len() as i64,
        V::Tuple(v) => v.len() as i64,
        V::Dict(v) => v.borrow().len() as i64,
        V::Set(v) => v.borrow().len() as i64,
        _ => panic!("TypeError: object has no length"),
    }
}

fn position(length: usize, index: i64) -> usize {
    let length = length as i128;

    let index = if index < 0 {
        length + index as i128
    } else {
        index as i128
    };

    if index < 0 || index >= length {
        panic!("IndexError: index out of range");
    }

    index as usize
}

fn get_index(collection: V, key: V) -> V {
    match collection {
        V::List(items) => {
            let data = items.borrow();
            let index = position(
                data.len(),
                index_integer(&key),
            );

            data[index].clone()
        }

        V::Tuple(items) => {
            let index = position(
                items.len(),
                index_integer(&key),
            );

            items[index].clone()
        }

        V::Str(text) => {
            let chars: Vec<char> = text.chars().collect();

            let index = position(
                chars.len(),
                index_integer(&key),
            );

            V::Str(chars[index].to_string())
        }

        V::Dict(entries) => {
            entries
                .borrow()
                .iter()
                .find(|(existing, _)| equal(existing, &key))
                .map(|(_, value)| value.clone())
                .expect("KeyError: key not found")
        }

        _ => panic!("TypeError: object is not subscriptable"),
    }
}

fn set_index(collection: V, key: V, value: V) {
    match collection {
        V::List(items) => {
            let mut data = items.borrow_mut();

            let index = position(
                data.len(),
                index_integer(&key),
            );

            data[index] = value;
        }

        V::Dict(entries) => {
            let mut data = entries.borrow_mut();

            for (existing, item) in data.iter_mut() {
                if equal(existing, &key) {
                    *item = value;
                    return;
                }
            }

            data.push((key, value));
        }

        _ => panic!("TypeError: unsupported item assignment"),
    }
}

fn get_attribute(object: V, field: &str) -> V {
    match object {
        V::Object(_, fields) => {
            fields
                .borrow()
                .get(field)
                .cloned()
                .unwrap_or_else(|| {
                    panic!("AttributeError: {}", field)
                })
        }

        _ => panic!("AttributeError: invalid object"),
    }
}

fn set_attribute(object: V, field: &str, value: V) {
    match object {
        V::Object(_, fields) => {
            fields.borrow_mut().insert(
                field.to_string(),
                value,
            );
        }

        _ => panic!("AttributeError: invalid object"),
    }
}

fn contains(collection: &V, item: &V) -> bool {
    match collection {
        V::Str(text) => {
            text.contains(as_string(item).as_str())
        }

        V::Dict(entries) => {
            entries
                .borrow()
                .iter()
                .any(|(key, _)| equal(key, item))
        }

        _ => {
            values(collection)
                .iter()
                .any(|value| equal(value, item))
        }
    }
}

fn compare(operator: &str, left: &V, right: &V) -> bool {
    match operator {
        "==" => equal(left, right),
        "!=" => !equal(left, right),
        "<" => less(left, right),
        ">" => less(right, left),
        "<=" => less(left, right) || equal(left, right),
        ">=" => less(right, left) || equal(left, right),
        "in" => contains(right, left),
        "not in" => !contains(right, left),
        "is" => identity(left, right),
        "is not" => !identity(left, right),
        _ => panic!("Unknown comparison"),
    }
}

fn floor_div(a: i64, b: i64) -> i64 {
    if b == 0 {
        panic!("ZeroDivisionError");
    }

    let quotient = a.checked_div(b)
        .expect("OverflowError: integer division");

    let remainder = a % b;

    if remainder != 0 && (remainder < 0) != (b < 0) {
        quotient - 1
    } else {
        quotient
    }
}

fn modulo(a: i64, b: i64) -> i64 {
    if b == 0 {
        panic!("ZeroDivisionError");
    }

    if a == i64::MIN && b == -1 {
        return 0;
    }

    let remainder = a % b;

    if remainder != 0 && (remainder < 0) != (b < 0) {
        remainder + b
    } else {
        remainder
    }
}

fn repeat(value: &V, count: i64) -> V {
    let count = count.max(0) as usize;

    match value {
        V::Str(text) => V::Str(text.repeat(count)),

        V::List(items) => {
            let source = items.borrow();

            let mut result = Vec::new();

            for _ in 0..count {
                result.extend(source.iter().cloned());
            }

            list(result)
        }

        V::Tuple(items) => {
            let mut result = Vec::new();

            for _ in 0..count {
                result.extend(items.iter().cloned());
            }

            V::Tuple(result)
        }

        _ => panic!("TypeError: cannot repeat object"),
    }
}

fn binary(operator: &str, left: V, right: V) -> V {
    if operator == "+" {
        match (&left, &right) {
            (V::Str(a), V::Str(b)) => {
                return V::Str(format!("{}{}", a, b));
            }

            (V::List(a), V::List(b)) => {
                let mut items = a.borrow().clone();

                items.extend(b.borrow().iter().cloned());

                return list(items);
            }

            (V::Tuple(a), V::Tuple(b)) => {
                let mut items = a.clone();

                items.extend(b.iter().cloned());

                return V::Tuple(items);
            }

            _ => {}
        }
    }

    if operator == "*" {
        if integral(&right) && matches!(
            &left,
            V::Str(_) | V::List(_) | V::Tuple(_)
        ) {
            return repeat(&left, integer(&right));
        }

        if integral(&left) && matches!(
            &right,
            V::Str(_) | V::List(_) | V::Tuple(_)
        ) {
            return repeat(&right, integer(&left));
        }
    }

    if integral(&left) && integral(&right) {
        let a = integer(&left);
        let b = integer(&right);

        match operator {
            "+" => return V::Int(
                a.checked_add(b).expect("OverflowError")
            ),

            "-" => return V::Int(
                a.checked_sub(b).expect("OverflowError")
            ),

            "*" => return V::Int(
                a.checked_mul(b).expect("OverflowError")
            ),

            "//" => return V::Int(floor_div(a, b)),

            "%" => return V::Int(modulo(a, b)),

            "&" => return V::Int(a & b),

            "|" => return V::Int(a | b),

            "^" => return V::Int(a ^ b),

            "<<" => {
                let shift = u32::try_from(b)
                    .expect("ValueError: negative shift");

                if shift >= 64 {
                    panic!("OverflowError: shift too large");
                }

                let result = (a as i128) << shift;

                return V::Int(
                    i64::try_from(result)
                        .expect("OverflowError: left shift")
                );
            }

            ">>" => {
                if b < 0 {
                    panic!("ValueError: negative shift count");
                }

                return V::Int(
                    if b >= 64 {
                        if a < 0 { -1 } else { 0 }
                    } else {
                        a >> b
                    }
                );
            }

            "**" if b >= 0 => {
                let exponent = u32::try_from(b)
                    .expect("OverflowError: exponent");

                return V::Int(
                    a.checked_pow(exponent)
                        .expect("OverflowError: exponent")
                );
            }

            _ => {}
        }
    }

    let a = number(&left);
    let b = number(&right);

    match operator {
        "+" => V::Float(a + b),
        "-" => V::Float(a - b),
        "*" => V::Float(a * b),

        "/" => {
            if b == 0.0 {
                panic!("ZeroDivisionError");
            }

            V::Float(a / b)
        }

        "//" => {
            if b == 0.0 {
                panic!("ZeroDivisionError");
            }

            V::Float((a / b).floor())
        }

        "%" => {
            if b == 0.0 {
                panic!("ZeroDivisionError");
            }

            let remainder = a % b;

            if remainder != 0.0
                && (remainder < 0.0) != (b < 0.0)
            {
                V::Float(remainder + b)
            } else {
                V::Float(remainder)
            }
        }

        "**" => {
            if a == 0.0 && b < 0.0 {
                panic!("ZeroDivisionError");
            }

            V::Float(a.powf(b))
        }

        _ => panic!("TypeError: invalid binary operator"),
    }
}

fn unary(operator: &str, value: V) -> V {
    match operator {
        "not" => V::Bool(!truth(&value)),

        "-" if integral(&value) => V::Int(
            integer(&value)
                .checked_neg()
                .expect("OverflowError")
        ),

        "-" => V::Float(-number(&value)),

        "+" if integral(&value) => V::Int(integer(&value)),

        "+" => V::Float(number(&value)),

        "~" => V::Int(!index_integer(&value)),

        _ => panic!("Invalid unary operator"),
    }
}

fn slice(
    collection: V,
    start: Option<i64>,
    stop: Option<i64>,
    step: Option<i64>,
) -> V {
    let items = values(&collection);

    let length = items.len() as i128;

    let step = step.unwrap_or(1) as i128;

    if step == 0 {
        panic!("ValueError: slice step cannot be zero");
    }

    let normalize = |value: i64| -> i128 {
        let mut value = value as i128;

        if value < 0 {
            value += length;
        }

        if step > 0 {
            value.clamp(0, length)
        } else {
            value.clamp(-1, length - 1)
        }
    };

    let mut current = match start {
        Some(value) => normalize(value),
        None if step > 0 => 0,
        None => length - 1,
    };

    let end = match stop {
        Some(value) => normalize(value),
        None if step > 0 => length,
        None => -1,
    };

    let mut result = Vec::new();

    while if step > 0 {
        current < end
    } else {
        current > end
    } {
        result.push(items[current as usize].clone());

        current += step;
    }

    match collection {
        V::Str(_) => {
            V::Str(
                result
                    .iter()
                    .map(display)
                    .collect::<Vec<_>>()
                    .concat()
            )
        }

        V::Tuple(_) => V::Tuple(result),

        V::List(_) => list(result),

        _ => panic!("TypeError: unsupported slice"),
    }
}

fn make_range(args: &[V]) -> Vec<V> {
    let (start, stop, step) = match args.len() {
        1 => (
            0,
            index_integer(&args[0]),
            1,
        ),

        2 => (
            index_integer(&args[0]),
            index_integer(&args[1]),
            1,
        ),

        3 => (
            index_integer(&args[0]),
            index_integer(&args[1]),
            index_integer(&args[2]),
        ),

        _ => panic!("TypeError: invalid range arguments"),
    };

    if step == 0 {
        panic!("ValueError: zero range step");
    }

    let mut result = Vec::new();

    let mut current = start as i128;
    let stop = stop as i128;
    let step = step as i128;

    while if step > 0 {
        current < stop
    } else {
        current > stop
    } {
        result.push(V::Int(current as i64));

        current += step;
    }

    result
}

fn sort_values(items: &mut [V]) {
    items.sort_by(|a, b| {
        if less(a, b) {
            std::cmp::Ordering::Less
        } else if less(b, a) {
            std::cmp::Ordering::Greater
        } else {
            std::cmp::Ordering::Equal
        }
    });
}

fn check_args(args: &[V], minimum: usize, maximum: usize) {
    if args.len() < minimum || args.len() > maximum {
        panic!("TypeError: invalid argument count");
    }
}

fn builtin(name: &str, args: Vec<V>) -> V {
    match name {
        "print" => {
            let text = args
                .iter()
                .map(display)
                .collect::<Vec<_>>()
                .join(" ");

            println!("{}", text);

            V::None
        }

        "input" => {
            check_args(&args, 0, 1);

            if let Some(prompt) = args.first() {
                print!("{}", display(prompt));

                io::stdout().flush().unwrap();
            }

            let mut line = String::new();

            if io::stdin().read_line(&mut line).unwrap() == 0 {
                panic!("EOFError");
            }

            if line.ends_with('\n') {
                line.pop();

                if line.ends_with('\r') {
                    line.pop();
                }
            }

            V::Str(line)
        }

        "len" => {
            check_args(&args, 1, 1);

            V::Int(length(&args[0]))
        }

        "range" => list(make_range(&args)),

        "str" => {
            check_args(&args, 0, 1);

            V::Str(
                args.first()
                    .map(display)
                    .unwrap_or_default()
            )
        }

        "int" => {
            check_args(&args, 0, 1);

            V::Int(
                args.first()
                    .map(integer)
                    .unwrap_or(0)
            )
        }

        "float" => {
            check_args(&args, 0, 1);

            V::Float(
                args.first()
                    .map(as_float)
                    .unwrap_or(0.0)
            )
        }

        "bool" => {
            check_args(&args, 0, 1);

            V::Bool(
                args.first()
                    .map(truth)
                    .unwrap_or(false)
            )
        }

        "list" => {
            check_args(&args, 0, 1);

            list(
                args.first()
                    .map(values)
                    .unwrap_or_default()
            )
        }

        "tuple" => {
            check_args(&args, 0, 1);

            V::Tuple(
                args.first()
                    .map(values)
                    .unwrap_or_default()
            )
        }

        "set" => {
            check_args(&args, 0, 1);

            make_set(
                args.first()
                    .map(values)
                    .unwrap_or_default()
            )
        }

        "dict" => {
            check_args(&args, 0, 1);

            if args.is_empty() {
                return dictionary(Vec::new());
            }

            if let V::Dict(entries) = &args[0] {
                return dictionary(entries.borrow().clone());
            }

            let mut pairs = Vec::new();

            for item in values(&args[0]) {
                let pair = values(&item);

                if pair.len() != 2 {
                    panic!("ValueError: dictionary pair");
                }

                pairs.push((
                    pair[0].clone(),
                    pair[1].clone(),
                ));
            }

            dictionary(pairs)
        }

        "abs" => {
            check_args(&args, 1, 1);

            if integral(&args[0]) {
                V::Int(
                    integer(&args[0])
                        .checked_abs()
                        .expect("OverflowError")
                )
            } else {
                V::Float(number(&args[0]).abs())
            }
        }

        "sum" => {
            check_args(&args, 1, 2);

            let mut result = args
                .get(1)
                .cloned()
                .unwrap_or(V::Int(0));

            for value in values(&args[0]) {
                result = binary("+", result, value);
            }

            result
        }

        "min" | "max" => {
            let items = if args.len() == 1 {
                values(&args[0])
            } else {
                args
            };

            let mut result = items
                .first()
                .cloned()
                .expect("ValueError: empty sequence");

            for value in items.iter().skip(1) {
                let replace = if name == "min" {
                    less(value, &result)
                } else {
                    less(&result, value)
                };

                if replace {
                    result = value.clone();
                }
            }

            result
        }

        "sorted" => {
            check_args(&args, 1, 1);

            let mut items = values(&args[0]);

            sort_values(&mut items);

            list(items)
        }

        "reversed" => {
            check_args(&args, 1, 1);

            let mut items = values(&args[0]);

            items.reverse();

            list(items)
        }

        "enumerate" => {
            check_args(&args, 1, 2);

            let start = args.get(1)
                .map(index_integer)
                .unwrap_or(0);

            let result = values(&args[0])
                .into_iter()
                .enumerate()
                .map(|(index, value)| {
                    V::Tuple(vec![
                        V::Int(start + index as i64),
                        value,
                    ])
                })
                .collect();

            list(result)
        }

        "zip" => {
            if args.is_empty() {
                return list(Vec::new());
            }

            let collections: Vec<Vec<V>> = args
                .iter()
                .map(values)
                .collect();

            let count = collections
                .iter()
                .map(Vec::len)
                .min()
                .unwrap_or(0);

            let result = (0..count)
                .map(|index| {
                    V::Tuple(
                        collections
                            .iter()
                            .map(|items| items[index].clone())
                            .collect()
                    )
                })
                .collect();

            list(result)
        }

        "all" => {
            check_args(&args, 1, 1);

            V::Bool(values(&args[0]).iter().all(truth))
        }

        "any" => {
            check_args(&args, 1, 1);

            V::Bool(values(&args[0]).iter().any(truth))
        }

        "pow" => {
            check_args(&args, 2, 2);

            binary("**", args[0].clone(), args[1].clone())
        }

        "round" => {
            check_args(&args, 1, 2);

            let value = number(&args[0]);

            if args.len() == 1 {
                return V::Int(
                    integer(&V::Float(value.round_ties_even()))
                );
            }

            let digits = index_integer(&args[1]);

            let scale = 10_f64.powf(digits as f64);

            V::Float(
                (value * scale).round_ties_even() / scale
            )
        }

        "ord" => {
            check_args(&args, 1, 1);

            let text = as_string(&args[0]);

            let mut chars = text.chars();

            let character = chars.next()
                .expect("TypeError: empty string");

            if chars.next().is_some() {
                panic!("TypeError: expected one character");
            }

            V::Int(character as i64)
        }

        "chr" => {
            check_args(&args, 1, 1);

            let code = u32::try_from(index_integer(&args[0]))
                .expect("ValueError: invalid character");

            V::Str(
                char::from_u32(code)
                    .expect("ValueError: invalid character")
                    .to_string()
            )
        }

        "type" => {
            check_args(&args, 1, 1);

            V::Str(format!(
                "<class '{}'>",
                typename(&args[0])
            ))
        }

        _ => panic!("Unknown builtin: {}", name),
    }
}

fn collection_method(
    object: V,
    name: &str,
    args: Vec<V>,
) -> V {
    match &object {
        V::List(items) => {
            match name {
                "append" => {
                    check_args(&args, 1, 1);

                    items.borrow_mut().push(args[0].clone());

                    return V::None;
                }

                "extend" => {
                    check_args(&args, 1, 1);

                    let additions = values(&args[0]);

                    items.borrow_mut().extend(additions);

                    return V::None;
                }

                "insert" => {
                    check_args(&args, 2, 2);

                    let mut data = items.borrow_mut();

                    let size = data.len() as i128;
                    let index = index_integer(&args[0]) as i128;

                    let index = if index < 0 {
                        (size + index).max(0)
                    } else {
                        index.min(size)
                    };

                    data.insert(
                        index as usize,
                        args[1].clone(),
                    );

                    return V::None;
                }

                "pop" => {
                    check_args(&args, 0, 1);

                    let mut data = items.borrow_mut();

                    let index = args.first()
                        .map(index_integer)
                        .unwrap_or(-1);

                    let pos = position(data.len(), index);

                    return data.remove(pos);
                }

                "clear" => {
                    check_args(&args, 0, 0);

                    items.borrow_mut().clear();

                    return V::None;
                }

                "reverse" => {
                    check_args(&args, 0, 0);

                    items.borrow_mut().reverse();

                    return V::None;
                }

                "sort" => {
                    check_args(&args, 0, 0);

                    sort_values(&mut items.borrow_mut());

                    return V::None;
                }

                "copy" => {
                    check_args(&args, 0, 0);

                    return list(items.borrow().clone());
                }

                "count" => {
                    check_args(&args, 1, 1);

                    return V::Int(
                        items.borrow()
                            .iter()
                            .filter(|item| equal(item, &args[0]))
                            .count() as i64
                    );
                }

                "index" | "remove" => {
                    check_args(&args, 1, 1);

                    let index = items.borrow()
                        .iter()
                        .position(|item| equal(item, &args[0]))
                        .expect("ValueError: item not found");

                    if name == "remove" {
                        items.borrow_mut().remove(index);

                        return V::None;
                    }

                    return V::Int(index as i64);
                }

                _ => {}
            }
        }

        V::Str(text) => {
            match name {
                "upper" => {
                    check_args(&args, 0, 0);
                    return V::Str(text.to_uppercase());
                }

                "lower" => {
                    check_args(&args, 0, 0);
                    return V::Str(text.to_lowercase());
                }

                "strip" => {
                    check_args(&args, 0, 0);
                    return string(text.trim());
                }

                "lstrip" => {
                    check_args(&args, 0, 0);
                    return string(text.trim_start());
                }

                "rstrip" => {
                    check_args(&args, 0, 0);
                    return string(text.trim_end());
                }

                "startswith" => {
                    check_args(&args, 1, 1);

                    return V::Bool(
                        text.starts_with(
                            as_string(&args[0]).as_str()
                        )
                    );
                }

                "endswith" => {
                    check_args(&args, 1, 1);

                    return V::Bool(
                        text.ends_with(
                            as_string(&args[0]).as_str()
                        )
                    );
                }

                "replace" => {
                    check_args(&args, 2, 2);

                    return V::Str(
                        text.replace(
                            as_string(&args[0]).as_str(),
                            as_string(&args[1]).as_str(),
                        )
                    );
                }

                "split" => {
                    check_args(&args, 0, 1);

                    let parts = if args.is_empty()
                        || matches!(args.first(), Some(V::None))
                    {
                        text.split_whitespace()
                            .map(string)
                            .collect()
                    } else {
                        let separator = as_string(&args[0]);

                        if separator.is_empty() {
                            panic!("ValueError: empty separator");
                        }

                        text.split(separator.as_str())
                            .map(string)
                            .collect()
                    };

                    return list(parts);
                }

                "join" => {
                    check_args(&args, 1, 1);

                    let parts: Vec<String> = values(&args[0])
                        .iter()
                        .map(as_string)
                        .collect();

                    return V::Str(parts.join(text));
                }

                "count" => {
                    check_args(&args, 1, 1);

                    let needle = as_string(&args[0]);

                    return V::Int(
                        text.matches(needle.as_str()).count()
                            as i64
                    );
                }

                "find" => {
                    check_args(&args, 1, 1);

                    let needle = as_string(&args[0]);

                    return V::Int(
                        text.find(needle.as_str())
                            .map(|index| {
                                text[..index].chars().count()
                                    as i64
                            })
                            .unwrap_or(-1)
                    );
                }

                "isalpha" => {
                    check_args(&args, 0, 0);

                    return V::Bool(
                        !text.is_empty()
                        && text.chars().all(char::is_alphabetic)
                    );
                }

                "isdigit" => {
                    check_args(&args, 0, 0);

                    return V::Bool(
                        !text.is_empty()
                        && text.chars().all(|c| c.is_ascii_digit())
                    );
                }

                _ => {}
            }
        }

        V::Dict(entries) => {
            match name {
                "get" => {
                    check_args(&args, 1, 2);

                    return entries.borrow()
                        .iter()
                        .find(|(key, _)| equal(key, &args[0]))
                        .map(|(_, value)| value.clone())
                        .unwrap_or_else(|| {
                            args.get(1)
                                .cloned()
                                .unwrap_or(V::None)
                        });
                }

                "keys" => {
                    check_args(&args, 0, 0);

                    return list(
                        entries.borrow()
                            .iter()
                            .map(|(key, _)| key.clone())
                            .collect()
                    );
                }

                "values" => {
                    check_args(&args, 0, 0);

                    return list(
                        entries.borrow()
                            .iter()
                            .map(|(_, value)| value.clone())
                            .collect()
                    );
                }

                "items" => {
                    check_args(&args, 0, 0);

                    return list(
                        entries.borrow()
                            .iter()
                            .map(|(key, value)| {
                                V::Tuple(vec![
                                    key.clone(),
                                    value.clone(),
                                ])
                            })
                            .collect()
                    );
                }

                "copy" => {
                    check_args(&args, 0, 0);

                    return dictionary(
                        entries.borrow().clone()
                    );
                }

                "clear" => {
                    check_args(&args, 0, 0);

                    entries.borrow_mut().clear();

                    return V::None;
                }

                "pop" => {
                    check_args(&args, 1, 2);

                    let position = entries.borrow()
                        .iter()
                        .position(|(key, _)| {
                            equal(key, &args[0])
                        });

                    if let Some(index) = position {
                        return entries
                            .borrow_mut()
                            .remove(index)
                            .1;
                    }

                    return args.get(1)
                        .cloned()
                        .expect("KeyError");
                }

                "update" => {
                    check_args(&args, 1, 1);

                    if let V::Dict(source) = &args[0] {
                        let additions = source.borrow().clone();

                        for (key, value) in additions {
                            set_index(
                                object.clone(),
                                key,
                                value,
                            );
                        }

                        return V::None;
                    }
                }

                _ => {}
            }
        }

        V::Set(items) => {
            match name {
                "add" => {
                    check_args(&args, 1, 1);

                    if !contains(&object, &args[0]) {
                        items.borrow_mut()
                            .push(args[0].clone());
                    }

                    return V::None;
                }

                "discard" | "remove" => {
                    check_args(&args, 1, 1);

                    if name == "remove"
                        && !contains(&object, &args[0])
                    {
                        panic!("KeyError");
                    }

                    items.borrow_mut()
                        .retain(|item| {
                            !equal(item, &args[0])
                        });

                    return V::None;
                }

                "clear" => {
                    check_args(&args, 0, 0);

                    items.borrow_mut().clear();

                    return V::None;
                }

                "copy" => {
                    check_args(&args, 0, 0);

                    return make_set(
                        items.borrow().clone()
                    );
                }

                "union" => {
                    check_args(&args, 1, 1);

                    let mut result = items.borrow().clone();

                    result.extend(values(&args[0]));

                    return make_set(result);
                }

                "intersection" | "difference" => {
                    check_args(&args, 1, 1);

                    let result = items.borrow()
                        .iter()
                        .filter(|item| {
                            let exists = contains(
                                &args[0],
                                item,
                            );

                            if name == "intersection" {
                                exists
                            } else {
                                !exists
                            }
                        })
                        .cloned()
                        .collect();

                    return make_set(result);
                }

                _ => {}
            }
        }

        _ => {}
    }

    panic!(
        "AttributeError: {} has no supported method {}",
        typename(&object),
        name,
    );
}
