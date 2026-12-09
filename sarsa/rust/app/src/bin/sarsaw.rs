//! `sarsaw`: the launcher without a console window, in place of `pythonw -m sarsa` (Start menu and desktop
//! shortcuts). Output goes to <home>/.cache/sarsa.log.
#![cfg_attr(windows, windows_subsystem = "windows")]

fn main() {
    std::process::exit(sarsa_web::launcher::main(
        std::env::args().skip(1).collect(),
    ));
}
