use proc_macro::TokenStream;

#[proc_macro]
pub fn generated_answer(_input: TokenStream) -> TokenStream {
    "42".parse().unwrap()
}

#[proc_macro]
pub fn generated_tag(_input: TokenStream) -> TokenStream {
    "\"buildrust-macro-v1\"".parse().unwrap()
}
