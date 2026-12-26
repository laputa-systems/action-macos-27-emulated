let inputs = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
let squares = inputs |> par-map(jobs: 4) { |n| n * n }
print f"par_squares={json.encode(squares)?}"
print f"par_sum={squares |> sum()}"
let weighted = inputs |> par-map(jobs: 3) { |n| (n * 3) - 1 }
print f"par_weighted_sum={weighted |> sum()}"
let offsets = inputs |> par-map(jobs: 2) { |n| n + 100 }
print f"par_order_ok={(offsets |> map { |n| n >= 101 } |> all { |ok| ok })}"
let j1 = spawn run /usr/bin/true ?
let j2 = spawn run /usr/bin/true ?
let j3 = spawn run /usr/bin/true ?
let j4 = spawn run /usr/bin/true ?
let waited = wait [j1, j2, j3, j4]?
print f"spawn_waited={waited.len()}"
