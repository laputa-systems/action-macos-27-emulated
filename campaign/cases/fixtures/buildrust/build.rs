use std::env;
use std::path::PathBuf;
use std::process::Command;

fn main() {
    let target = env::var("TARGET").unwrap();
    let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
    println!("cargo:rerun-if-changed=csrc/mix.c");
    println!("cargo:rerun-if-changed=build.rs");

    let cc_key = format!("CC_{}", target.replace('-', "_"));
    let cc = env::var(&cc_key).or_else(|_| env::var("CC")).unwrap_or_else(|_| "cc".to_string());
    let obj = out_dir.join("mix.o");
    let status = Command::new(&cc)
        .args(["-c", "csrc/mix.c", "-o"])
        .arg(&obj)
        .status()
        .expect("failed to run C compiler from build script");
    assert!(status.success(), "C compiler failed");
    println!("cargo:rustc-link-arg={}", obj.display());

    let darwin_target = target.ends_with("apple-darwin");
    println!("cargo:rustc-env=BUILD_TARGET_IS_DARWIN={}", if darwin_target { "1" } else { "0" });
}
