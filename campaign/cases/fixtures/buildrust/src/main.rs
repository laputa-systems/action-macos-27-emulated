use buildrust_macros::{generated_answer, generated_tag};

extern "C" {
    fn c_mix(a: i64, b: i64) -> i64;
    fn c_tag() -> *const std::os::raw::c_char;
}

fn main() {
    let tag = unsafe { std::ffi::CStr::from_ptr(c_tag()) }.to_str().unwrap();
    let mix = unsafe { c_mix(2, 3) };
    let mix2 = unsafe { c_mix(10, 4) };
    println!("buildrust_ok=1");
    println!("c_tag={}", tag);
    println!("c_mix={}", mix);
    println!("c_mix2={}", mix2);
    println!("macro_value={}", generated_answer!());
    println!("macro_tag={}", generated_tag!());
    println!("build_target_is_darwin={}", env!("BUILD_TARGET_IS_DARWIN"));
}
