from pathlib import Path
p=Path("user/src/bin/agent_scenario.rs")
s=p.read_text()
a=s.index("fn benchmark(")
b=s.index("fn lease_test(",a)
s=s[:a]+'''fn benchmark(a: &mut Agent) -> Outcome<()> {
    verify_tool_context(a)?;
    let target = a.create("indexed_target", b"report", b"target", b"benchmark entry")?;
    let mut filters = Vec::new();
    filter(&mut filters, FS_TYPE, b"report");
    filter(&mut filters, FS_TAGS, b"target");
    let mut count = 1;
    for size in [32, 128, 512, 1024] {
        while count < size {
            a.create(&format!("record_{count}"), b"report", b"background", b"benchmark entry")?;
            count += 1;
        }
        assert_eq!(a.lookup(&filters)?, target);
        assert_eq!(scan_for_report(a, target)?, size);
        for batch in 0..6 {
            for indexed in [batch % 2 == 0, batch % 2 != 0] {
                let start = get_time();
                let mut scanned = 0;
                for _ in 0..20 {
                    if indexed { assert_eq!(a.lookup(&filters)?, target); }
                    else { scanned += scan_for_report(a, target)?; }
                }
                println!("INDEX size={} batch={} indexed={} rounds=20 elapsed_ms={} scan_rows={}", size, batch, indexed, get_time()-start, scanned);
            }
        }
    }
    Ok(())
}

fn dispatch_count(a: &mut Agent) -> Outcome<u64> {
    field(a.call(GET_RESOURCE_USAGE, &[])?, 48)
}

fn scheduling(a: &mut Agent) -> Outcome<()> {
    let file = a.create("schedule_target", b"report", b"sched", b"0")?;
    for trial in 0..30usize {
        for group in 0..4 {
            let period = [0usize, 10, 50, 100][(group + trial) % 4];
            a.call(FS_WRITE, &[Number(file), Number(0), Bytes(b"0")])?;
            let pid = checked(fork())?;
            if pid == 0 {
                if period == 0 { events::watch_file(file as usize)?; }
                let before = dispatch_count(a)?;
                let mut polls = 0;
                if period == 0 {
                    let event = events::wait()?;
                    assert_eq!(event.source, file);
                } else {
                    loop {
                        sleep(period);
                        let data = a.call(FS_READ, &[Number(file), Number(0), Number(1)])?;
                        if data == b"1" { break; }
                        polls += 1;
                    }
                }
                let detected = get_time();
                let after = dispatch_count(a)?;
                println!("SCHED trial={} period={} detected={} dispatches={} polls={}",
                    trial, period, detected, after-before, polls);
                return Ok(());
            }
            if period == 0 {
                let limit = get_time() + 1000;
                let mut info = AgentInfo::default();
                loop {
                    checked(sys_agent_info(pid as usize, &mut info))?;
                    if info.loop_state == 3 { break; }
                    assert!(get_time() < limit);
                    sleep(5);
                }
            }
            let delay = 1000 + ((trial * 73 + 19) % 121);
            sleep(delay);
            let started = get_time();
            a.call(FS_WRITE, &[Number(file), Number(0), Bytes(b"1")])?;
            let mut code = 0;
            checked(waitpid(pid as usize, &mut code))?;
            assert_eq!(code, 0);
            println!("TRIGGER trial={} period={} written={} planned_ms={}", trial, period, started, delay);
        }
    }
    Ok(())
}

'''+s[b:]
s=s.replace("        monitor(&mut agent)","        scheduling(&mut agent)")
s=s.replace("Number(600)","Number(2000)")
s=s.replace("    assert_eq!(reply.data, b\"scheduler ready\");","    assert_eq!(reply.data, b\"scheduler ready\");\n    println!(\"LEASE_EVENT phase=read ms={} code=0\", get_time());",1)
s=s.replace("    assert_eq!(write.error, -13);","    assert_eq!(write.error, -13);\n    println!(\"LEASE_EVENT phase=write ms={} code={} expiry={} handle={} file={}\", get_time(), write.error, info.lease_expiry_ms, handle, info.resource_id);",1)
s=s.replace("    println!(\n        \"LEASE_TEST", "    println!(\"LEASE_EVENT phase=expired ms={} code={}\", get_time(), expired.error);\n    println!(\n        \"LEASE_TEST",1)
s=s.replace("    assert_ne!(field(receipt, 40)?, 0);",'''    assert_ne!(field(receipt, 40)?, 0);
    println!("LEASE_RECEIPT ms={} pid={} instance={} file={} handle={} bytes={} sequence={}",
        get_time(), field(receipt,0)?, field(receipt,8)?, field(receipt,16)?, field(receipt,24)?,
        field(receipt,32)?, field(receipt,40)?);''',1)
p.write_text(s)
