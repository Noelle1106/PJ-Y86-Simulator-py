import sys
import json
import struct

AOK, HLT, ADR, INS = 1, 2, 3, 4
RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI = range(8)
R8, R9, R10, R11, R12, R13, R14, RNONE = range(8, 16)
I_HALT, I_NOP, I_RRMOVQ, I_IRMOVQ = range(4)
I_RMMOVQ, I_MRMOVQ, I_ALU, I_JMP = range(4, 8)
I_CALL, I_RET, I_PUSHQ, I_POPQ = range(8, 12)
MASK64 = 0xFFFFFFFFFFFFFFFF

class Y86Simulator:
    def __init__(self, mem_size=8192):
        self.REG_NAMES = {i: n for i, n in enumerate(("rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi", "r8", "r9", "r10", "r11", "r12", "r13", "r14"))}
        self.mem_size = mem_size
        self.memory = bytearray(mem_size)
        self.PC, self.STAT = 0, AOK
        self.REG = {i: 0 for i in range(16)}
        self.CC = {"ZF": 1, "SF": 0, "OF": 0}
        self.icode, self.ifun = I_NOP, 0
        self.rA = self.rB = RNONE
        self.valC = self.valP = self.valA = self.valB = self.valE = self.valM = 0
        self.Cnd = False
        self.trace = []

    def to_signed64(self, val):
        val &= MASK64
        return val - (1 << 64) if val & (1 << 63) else val

    def sign_extend(self, val, bits=64):
        sign = 1 << (bits - 1)
        return (val & (sign - 1)) - (val & sign)

    def uint64(self, val):
        return val & MASK64

    def read_mem(self, addr, size):
        if addr < 0 or size < 0 or addr + size > self.mem_size:
            self.STAT = ADR
            return 0
        data = self.memory[addr:addr + size]
        if size == 1:
            return data[0]
        if size == 8:
            return struct.unpack('<Q', data)[0]
        return 0

    def write_mem(self, addr, size, val):
        if addr < 0 or size < 0 or addr + size > self.mem_size:
            self.STAT = ADR
            return
        if size == 8:
            self.memory[addr:addr + 8] = struct.pack('<Q', self.uint64(val))

    def check_cond(self, ifun):
        zf, sf, of = self.CC["ZF"], self.CC["SF"], self.CC["OF"]
        return {
            0: True, 1: bool((sf ^ of) or zf), 2: bool(sf ^ of),
            3: bool(zf), 4: not zf, 5: not (sf ^ of),
            6: bool(not (sf ^ of) and not zf)
        }.get(ifun, False)

    def fetch(self):
        if self.PC < 0 or self.PC >= self.mem_size:
            self.STAT = ADR
            return
        byte0 = self.read_mem(self.PC, 1)
        if self.STAT != AOK:
            return
        self.icode, self.ifun = byte0 >> 4, byte0 & 0xF
        valid = {0:{0}, 1:{0}, 2:set(range(7)), 3:{0}, 4:{0}, 5:{0}, 6:set(range(4)), 7:set(range(7)), 8:{0}, 9:{0}, 10:{0}, 11:{0}}
        if self.icode not in valid or self.ifun not in valid[self.icode]:
            self.STAT = INS
            return
        if self.icode == I_HALT:
            self.STAT = HLT
            return
        need_reg = self.icode in {2, 3, 4, 5, 6, 10, 11}
        need_const = self.icode in {3, 4, 5, 7, 8}
        pos = self.PC + 1
        self.rA = self.rB = RNONE
        self.valC = 0
        if need_reg:
            rb = self.read_mem(pos, 1)
            if self.STAT != AOK:
                return
            self.rA, self.rB = rb >> 4, rb & 0xF
            pos += 1
            if self.icode in {2, 4, 5, 6} and (self.rA == RNONE or self.rB == RNONE):
                self.STAT = INS
                return
            if self.icode == 3 and (self.rA != RNONE or self.rB == RNONE):
                self.STAT = INS
                return
            if self.icode in {10, 11} and (self.rA == RNONE or self.rB != RNONE):
                self.STAT = INS
                return
        if need_const:
            self.valC = self.read_mem(pos, 8)
            if self.STAT != AOK:
                return
            pos += 8
        self.valP = pos

    def decode(self):
        srcA = srcB = RNONE
        if self.icode in {2, 4, 6, 10}:
            srcA = self.rA
        elif self.icode in {9, 11}:
            srcA = RSP
        if self.icode in {4, 5, 6}:
            srcB = self.rB
        elif self.icode in {8, 9, 10, 11}:
            srcB = RSP
        self.valA = self.REG.get(srcA, 0) if srcA != RNONE else 0
        self.valB = self.REG.get(srcB, 0) if srcB != RNONE else 0

    def execute(self):
        self.valE, self.Cnd = 0, False
        if self.icode == 2:
            self.valE = self.valA
        elif self.icode == 3:
            self.valE = self.valC
        elif self.icode in {4, 5}:
            self.valE = self.valB + self.valC
        elif self.icode == 6:
            a, b = self.to_signed64(self.valA), self.to_signed64(self.valB)
            if self.ifun == 0:
                raw = b + a
                wrapped = self.to_signed64(raw)
                of = (a >= 0 and b >= 0 and wrapped < 0) or (a < 0 and b < 0 and wrapped >= 0)
            elif self.ifun == 1:
                raw = b - a
                wrapped = self.to_signed64(raw)
                of = (b >= 0 and a < 0 and wrapped < 0) or (b < 0 and a >= 0 and wrapped >= 0)
            elif self.ifun == 2:
                raw, of = self.valB & self.valA, False
            else:
                raw, of = self.valB ^ self.valA, False
            self.valE = self.uint64(raw)
            signed = self.to_signed64(self.valE)
            self.CC = {"ZF": int(self.valE == 0), "SF": int(signed < 0), "OF": int(of)}
        elif self.icode in {8, 10}:
            self.valE = self.valB - 8
        elif self.icode in {9, 11}:
            self.valE = self.valB + 8
        if self.icode in {2, 7}:
            self.Cnd = self.check_cond(self.ifun)
        self.valE = self.uint64(self.valE)

    def memory_stage(self):
        self.valM = 0
        if self.icode == 4:
            self.write_mem(self.valE, 8, self.valA)
        elif self.icode == 5:
            self.valM = self.read_mem(self.valE, 8)
        elif self.icode == 10:
            self.write_mem(self.valE, 8, self.valA)
        elif self.icode == 11:
            self.valM = self.read_mem(self.valA, 8)
        elif self.icode == 8:
            self.write_mem(self.valE, 8, self.valP)
        elif self.icode == 9:
            self.valM = self.read_mem(self.valA, 8)

    def write_back(self):
        dstE = dstM = RNONE
        if self.icode == 2 and self.Cnd:
            dstE = self.rB
        elif self.icode in {3, 6}:
            dstE = self.rB
        elif self.icode in {8, 9, 10, 11}:
            dstE = RSP
        if self.icode in {5, 11}:
            dstM = self.rA
        if dstE != RNONE:
            self.REG[dstE] = self.uint64(self.valE)
        if dstM != RNONE:
            self.REG[dstM] = self.uint64(self.valM)

    def update_pc(self):
        if self.icode == 8 or (self.icode == 7 and self.Cnd):
            self.PC = self.valC
        elif self.icode == 9:
            self.PC = self.valM
        else:
            self.PC = self.valP

    def dump_state(self):
        mem_dump = {}
        for addr in range(0, self.mem_size, 8):
            val = struct.unpack('<q', self.memory[addr:addr + 8])[0]
            if val != 0:
                mem_dump[str(addr)] = val
        self.trace.append({"CC": dict(self.CC), "MEM": mem_dump, "PC": self.PC,
                           "REG": {self.REG_NAMES[k]: self.to_signed64(v) for k, v in sorted(self.REG.items()) if k != RNONE},
                           "STAT": self.STAT})

    def load_program(self, file_obj):
        for line in file_obj:
            idx = line.find('|')
            code = line[:idx].strip() if idx != -1 else line.strip()
            if ':' not in code:
                continue
            addr_str, data_str = code.split(':', 1)
            if addr_str.strip() and data_str.strip():
                addr = int(addr_str.strip(), 16)
                for i, b in enumerate(bytes.fromhex(data_str.strip())):
                    if addr + i < self.mem_size:
                        self.memory[addr + i] = b

    def run(self):
        while self.STAT == AOK:
            self.fetch()
            if self.STAT != AOK:
                self.dump_state()
                break
            self.decode()
            self.execute()
            self.memory_stage()
            self.write_back()
            if self.STAT != AOK:
                self.dump_state()
                break
            self.update_pc()
            self.dump_state()
        print(json.dumps(self.trace, indent=4))

if __name__ == "__main__":
    sim = Y86Simulator()
    sim.load_program(sys.stdin)
    sim.run()
