//! `sarsa`: the Rust launcher, in place of `python -m sarsa` (serve, --app, log, new, stats, --home).

fn main() {
    std::process::exit(sarsa_web::launcher::main(
        std::env::args().skip(1).collect(),
    ));
}
