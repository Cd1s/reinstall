"""Minimal Apple-format device tree fixture for an OCI A1 EL1 handoff.
Only a single CPU is described. No pretend Apple identity or root disk.
"""
import struct
def q(*values): return struct.pack('<'+'Q'*len(values),*values)
def w(*values): return struct.pack('<'+'I'*len(values),*values)
def node(name,properties,children=()):
    props={'name':name.encode()+b'\0',**properties}
    raw=w(len(props),len(children))
    for key,val in props.items():
        assert len(key)<32
        raw+=key.encode().ljust(32,b'\0')+w(len(val))+val+b'\0'*(-len(val)%4)
    return raw+b''.join(children)

def tree():
    cpu=node('cpu0',{'device_type':b'cpu\0','reg':w(0),'state':b'running\0',
                    'timebase-frequency':w(25000000)})
    intc=node('intc',{'compatible':b'arm,gic-v3\0','reg':q(0,0x10000,0xa0000,0xf60000)})
    uart=node('uart0',{'compatible':b'arm,pl011\0','reg':q(0x1000000,0x1000)})
    io=node('arm-io',{'#address-cells':w(2),'#size-cells':w(2),
                      'ranges':q(0,0x08000000,0x04000000)},[intc,uart])
    return node('device-tree',{'model':b'OCI-A1-handoff-test\0','#address-cells':w(2),
                               '#size-cells':w(2)},[node('chosen',{'boot-args':b'-v\0'}),
                               node('cpus',{},[cpu]),io])
