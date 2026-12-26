let shell = process.which("/bin/sh")?
print f"which_sh={shell.name == "sh"}"
let probe = run.capture --text /bin/sh -c "echo out-line; echo err-line >&2; exit 7"
print f"capture_exit={probe.status.exit_code()?} capture_out={probe.stdout.trim()} capture_err={probe.stderr.trim()}"
let true_status = process.run(process.command_argv("/usr/bin/true", ["true"]))?
print f"true_exit={true_status.exit_code()?}"
let seven_status = process.run(process.command_argv("/bin/sh", ["sh", "-c", "exit 7"]))?
print f"seven_exit={seven_status.exit_code()?}"
let first = spawn run /usr/bin/true ?
let second = spawn run /bin/sh -c "exit 3" ?
let statuses = wait [first, second]?
print f"spawn_wait={statuses.len()}"
