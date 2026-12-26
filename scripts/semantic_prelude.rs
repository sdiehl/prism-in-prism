// Export only the implicit library. No project source is read.
fn main() {
    let src = prism::with_prelude("fn main() = ()");
    let roots = prism::default_roots(std::path::Path::new("."));
    let x = prism::driver::namespace_layers(&src, &roots).unwrap();
    let checked = prism::driver::check_on(&src, &roots).unwrap();
    for (k, v) in x.defs {
        if k.as_str() != "main" {
            println!("def {}\t{}", k.as_str(), v);
        }
    }
    for d in &checked.defs.decls {
        if d.name != "main" {
            let display = checked.show_sig(d);
            let signature = d.ty.show();
            println!("type {}\t{}", d.name, display);
            if signature != display {
                println!("signature {}\t{}", d.name, signature);
            }
        }
    }
    for (n, m) in [
        ("class", x.classes),
        ("shape", x.shapes),
        ("instance", x.instances),
    ] {
        for (k, v) in m {
            println!("{n} {k}\t{v}");
        }
    }
}
