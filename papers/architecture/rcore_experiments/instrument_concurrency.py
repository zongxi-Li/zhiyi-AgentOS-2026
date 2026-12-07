from pathlib import Path
import sys

p=Path("user/src/bin/agent_scenario.rs")
s=p.read_text()
a=s.index("fn benchmark(")
b=s.index("fn lease_test(", a)
s=s[:a]+'''fn compare_index(a: &mut Agent) -> Outcome<()> {
    let mut files = Vec::new();
    for i in 0..512 {
        files.push(a.create(&format!("bench_{i}"), b"report",
            if i == 0 { b"target" } else { b"other" }, b"scheduler=ready")?);
    }
    let mut filter_tlv = Vec::new();
    filter(&mut filter_tlv, FS_TYPE, b"report");
    filter(&mut filter_tlv, FS_TAGS, b"target");
    for batch in 0..8 {
        let start = get_time();
        for offset in 0..24 {
            let name = format!("new_{batch}_{offset}");
            a.call(FS_CREATE, &[Text(&name)])?;
        }
        println!("MAINT op=create batch={} rounds=24 elapsed_ms={}", batch, get_time()-start);
        let start = get_time();
        for i in 0..48 {
            let tag: &[u8] = if i % 2 == 0 { b"other-a" } else { b"other-b" };
            a.call(FS_ATTR_SET, &[Number(files[1]), Number(FS_TAGS as u64), Bytes(tag)])?;
        }
        println!("MAINT op=tag batch={} rounds=48 elapsed_ms={}", batch, get_time()-start);
        let start = get_time();
        for _ in 0..48 {
            a.call(FS_WRITE, &[Number(files[1]), Number(0), Bytes(b"scheduler=alert")])?;
        }
        println!("MAINT op=write batch={} rounds=48 elapsed_ms={}", batch, get_time()-start);
        let start = get_time();
        for _ in 0..64 {
            assert_eq!(a.lookup(&filter_tlv)?, files[0]);
        }
        println!("MAINT op=query batch={} rounds=64 elapsed_ms={}", batch, get_time()-start);
    }
    Ok(())
}

fn count_dispatch(a: &mut Agent) -> Outcome<u64> {
    field(a.call(GET_RESOURCE_USAGE, &[])?, 48)
}

fn concurrent(a: &mut Agent) -> Outcome<()> {
    let mut targets = Vec::new();
    for index in 0..16 {
        targets.push(a.create(&format!("target_{index}"), b"report", b"sched", b"0")?);
    }
    let other = a.create("noise", b"report", b"sched", b"x")?;
    for n in [1, 4, 8, 16] {
        for trial in 0..8 {
            for step in 0..2 {
                let timed_poll = (trial + step) % 2 == 0;
                let method = if timed_poll { "poll50" } else { "event" };
                let mut children = Vec::new();
                for (index, &file) in targets[..n].iter().enumerate() {
                    a.call(FS_WRITE, &[Number(file), Number(0), Bytes(b"0")])?;
                    let pid = checked(fork())?;
                    if pid != 0 {
                        children.push(pid);
                        continue;
                    }
                    if !timed_poll { events::watch_file(file as usize)?; }
                    let start = count_dispatch(a)?;
                    let mut probes = 0;
                    if timed_poll {
                        loop {
                            sleep(50);
                            if a.call(FS_READ, &[Number(file), Number(0), Number(1)])? == b"1" {
                                break;
                            }
                            probes += 1;
                        }
                    } else {
                        let event = events::wait()?;
                        assert_eq!(event.source, file);
                    }
                    let detected = get_time();
                    let delta = count_dispatch(a)? - start;
                    user_lib::print!("{}", format!("CONC n={n} trial={trial} method={method} worker={index} detected={detected} dispatches={delta} empty_polls={probes}\\n"));
                    return Ok(());
                }
                if !timed_poll {
                    for &pid in &children {
                        let deadline = get_time() + 1000;
                        let mut info = AgentInfo::default();
                        loop {
                            checked(sys_agent_info(pid as usize, &mut info))?;
                            if info.loop_state == 3 { break; }
                            assert!(get_time() < deadline);
                            sleep(5);
                        }
                    }
                }
                for _ in 0..4 {
                    sleep(180);
                    a.call(FS_WRITE, &[Number(other), Number(0), Bytes(b"x")])?;
                }
                if !timed_poll {
                    for &pid in &children {
                        let mut info = AgentInfo::default();
                        checked(sys_agent_info(pid as usize, &mut info))?;
                        assert_eq!(info.loop_state, 3);
                    }
                    println!("NOISE n={} trial={} still_waiting={}", n, trial, n);
                }
                sleep(280 + (trial * 37) % 73);
                for (index, &file) in targets[..n].iter().enumerate() {
                    let written = get_time();
                    a.call(FS_WRITE, &[Number(file), Number(0), Bytes(b"1")])?;
                    user_lib::print!("{}", format!("CONC_WRITE n={n} trial={trial} method={method} worker={index} written={written}\\n"));
                }
                for pid in children {
                    let mut code = 0;
                    checked(waitpid(pid as usize, &mut code))?;
                    assert_eq!(code, 0);
                }
            }
        }
    }
    Ok(())
}

'''+s[b:]
s=s.replace("        monitor(&mut agent)", "        concurrent(&mut agent)",1).replace("        benchmark(&mut agent)", "        compare_index(&mut agent)",1)
p.write_text(s)
if len(sys.argv)>1 and sys.argv[1]=="scan":
    p=Path("os/src/agent_fs.rs")
    s=p.read_text()
    a=s.index("        if let Some(old) = old.filter")
    b=s.index("        Ok(())",a)
    s=s[:a]+"        let _ = old;\n"+s[b:]
    a=s.index("        let owner_key = match &access")
    b=s.index("        let header",a)
    s=s[:a]+s[b:]
    s=s.replace("""            if id <= after
                || ranges[..count]
                    .iter()
                    .any(|r| r.binary_search_by_key(&id, |p| p.1).is_err())
            {""","            if id <= after {",1)
    s=s.replace("""            Scope::Owner(_) => ranges[..count]
                .iter()
                .min_by_key(|r| r.len())
                .is_some_and(|r| r.iter().any(|(_, id)| visit(*id))),""","""            Scope::Owner(_) => (after.saturating_add(1)..=cat.rows.len()).any(&mut visit),""",1)
    p.write_text(s)
