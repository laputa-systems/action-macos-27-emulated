tempdir box {
  let alpha = fp"{box}/alpha.txt"
  alpha.write("xsh-fs-workload\n")?
  let nested = fp"{box}/nested"
  nested.mkdir()?
  let payload = bytes.from_ints([0, 1, 2, 255])?
  fp"{box}/nested/data.bin".write(payload)?
  let text = alpha.read_text()?
  print f"write_read={text == "xsh-fs-workload\n"}"
  let alpha_size = fs.stat(alpha)?.size
  print f"alpha_size={alpha_size}"
  let binary = fp"{box}/nested/data.bin".read_bytes()?
  print f"binary_len={binary.len()} binary_matches={binary == payload}"
  let link = fp"{box}/link.txt"
  link.symlink(to: alpha)?
  print f"symlink_read={link.read_text()? == "xsh-fs-workload\n"}"
  let renamed = fp"{box}/moved.bin"
  fp"{box}/nested/data.bin".rename(to: renamed)?
  print f"rename_old_absent={(fp"{box}/nested/data.bin".exists()? == false)} rename_new_present={renamed.exists()?}"
  let names = fs.children(box, stat: false)? |> sort-by .name |> map .name
  print f"children={names.join(",")}"
  alpha.remove()?
  print f"alpha_removed={alpha.exists()? == false} dangling_read_fails={link.read_text() is Err(_)}"
  let after = fs.children(box, stat: false)? |> sort-by .name |> map .name
  print f"children_after={after.join(",")}"
}
