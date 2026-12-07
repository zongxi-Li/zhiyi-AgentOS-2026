from pathlib import Path

p=Path("user/src/bin/agent_scenario.rs")
s=p.read_text()
i=s.index("fn benchmark(")
s=s[:i]+'''fn noise_dispatches(a: &mut Agent) -> Outcome<u64> {
    field(a.call(GET_RESOURCE_USAGE, &[])?, 48)
}

fn noisy_watch(a: &mut Agent) -> Outcome<()> {
    let target = a.create("noise_target", b"report", b"experiment", b"0")?;
    let noise = a.create("noise_source", b"report", b"experiment", b"x")?;
    for rate in [0usize, 5, 10, 20, 40] {
        for trial in 0..6 {
            for order in 0..3 {
                let method = (order + trial) % 3;
                a.call(FS_WRITE, &[Number(target), Number(0), Bytes(b"0")])?;
                let pid = checked(fork())?;
                if pid == 0 {
                    match method {
                        1 => events::watch(event_mask(FILE_CHANGED))?,
                        2 => events::watch_file(target as usize)?,
                        _ => {}
                    }
                    let initial_dispatch = noise_dispatches(a)?;
                    let mut empty_checks = 0;
                    let mut irrelevant_wakes = 0;
                    let mut dropped = 0;
                    if method == 0 {
                        loop {
                            sleep(50);
                            if a.call(FS_READ, &[Number(target), Number(0), Number(1)])? == b"1" {
                                break;
                            }
                            empty_checks += 1;
                        }
                    } else {
                        loop {
                            let event = events::wait()?;
                            dropped += event.dropped;
                            if event.source == target {
                                assert_eq!(a.call(FS_READ, &[Number(target), Number(0), Number(1)])?, b"1");
                                break;
                            }
                            assert_eq!(event.source, noise);
                            irrelevant_wakes += 1;
                        }
                    }
                    let detected = get_time();
                    let dispatches = noise_dispatches(a)? - initial_dispatch;
                    user_lib::print!("{}", format!("FILTER rate={rate} trial={trial} method={method} detected={detected} dispatches={dispatches} empty_checks={empty_checks} irrelevant_wakes={irrelevant_wakes} dropped={dropped}\\n"));
                    return Ok(());
                }
                if method != 0 {
                    let mut info = AgentInfo::default();
                    let deadline = get_time() + 1000;
                    loop {
                        checked(sys_agent_info(pid as usize, &mut info))?;
                        if info.loop_state == 3 { break; }
                        assert!(get_time() < deadline);
                        sleep(5);
                    }
                }
                let began = get_time() as usize;
                for noise_write in 0..rate {
                    let deadline = began + (noise_write + 1) * 1000 / rate;
                    sleep(deadline.saturating_sub(get_time() as usize));
                    a.call(FS_WRITE, &[Number(noise), Number(0), Bytes(b"x")])?;
                }
                let target_deadline = began + 1050 + (trial * 13) % 47;
                sleep(target_deadline.saturating_sub(get_time() as usize));
                let written = get_time();
                a.call(FS_WRITE, &[Number(target), Number(0), Bytes(b"1")])?;
                let mut code = 0;
                checked(waitpid(pid as usize, &mut code))?;
                assert_eq!(code, 0);
                user_lib::print!("{}", format!("FILTER_WRITE rate={rate} trial={trial} method={method} written={written} began={began} noise_writes={rate}\\n"));
            }
        }
    }
    Ok(())
}

'''+s[i:]
s=s.replace("        monitor(&mut agent)", "        noisy_watch(&mut agent)", 1)
p.write_text(s)
