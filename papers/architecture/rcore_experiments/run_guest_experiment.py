from pathlib import Path
import os,select,shutil,signal,subprocess,sys,time
mode=sys.argv[1]
work=Path('/tmp/zhiyi-react-build')
image=work/f'bench-{mode}.img'
shutil.copyfile(work/'bench-pristine.img',image)
cmd=['make','-C','os','run-existing','OSCODE=0','QEMU_FORWARD=',
     f'KERNEL_BIN={work}/bench-os.bin',f'FS_IMG={image}']
proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
sent=False
out=bytearray()
try:
    with (work/f'bench-{mode}.log').open('wb') as log:
        deadline=time.monotonic()+420
        while time.monotonic()<deadline:
            if not select.select([proc.stdout],[],[],1)[0]:continue
            chunk=os.read(proc.stdout.fileno(),65536)
            if not chunk:break
            log.write(chunk);log.flush();out.extend(chunk)
            if b'>> ' in out and not sent:
                proc.stdin.write(f'agent_demo {mode}\n'.encode());proc.stdin.flush();sent=True
            if b'exit=0 domain_release=0' in out:break
            if any(b'exit=' in line and b'domain_release=' in line for line in out.split(b'\n')[:-1]):break
    if b'exit=0 domain_release=0' not in out:
        print(out[-5000:].decode(errors='replace'));sys.exit(1)
    print(mode,'passed',len(out))
finally:
    if proc.poll() is None:
        os.killpg(proc.pid,signal.SIGTERM);proc.wait(timeout=8)
