; Synthetic Commodore 900 boot ROM - stage S4 (docs/02 section 4):
; S1 (PSA + reset + SCC init + banner) plus RAM sizing, Z8010 MMU setup,
; keyboard enable, CRTC (HD6845) init, and the Coherent disk boot with
; the boot-block load-table walk (docs/03).
;
; Console ports [C: docs/07 section 5]: status 0x0101 (bit 1 = TX ready),
; data 0x0111; SCC WRn select via WR0 at 0x0101 then value at 0x0101.
; MMU: Special I/O port = (cmd << 8) | 0xFC [C: docs/07 section 4];
; descriptor fields via cmd 08 (base BAH/BAL), 09 (limit), 0A (attr),
; SAR via 01, DSC via 20, mode via 00.  Keyboard enable port 0x0205
; bit 0x02 [S: Coherent console driver].  CRTC ports 0x0410/0x0412/0x0418
; with the HD6845_PARAMS table [C: docs/07 section 5].

        org 0
        dw 0xE81B, 0xC000       ; PSA: reserved word, FCW segmented+system [C]
        dw 0x0000, reset        ; reset PC longword: segment 0, offset reset

        org 0x20
reset:
        lda rr14, 0x0F0000      ; stack in segment 15 (motherboard DRAM [C])
        ld r15, #0xFFF0
        call scc_init
        lda rr4, banner1
        call puts
        call ram_size           ; r8 = populated 64K segments from seg 8 up
        lda rr4, msg_mem
        call puts
        ld r1, r8               ; mult rr0,r2: dividend = (r0<<16)|r1
        ld r0, #0
        ld r2, #64
        mult rr0, r2            ; r1 = low word = KB count
        ld r0, r1
        call putdec
        lda rr4, msg_kok
        call puts
        call mmu_setup
        call kbd_enable
        call crtc_init
        call disk_boot
park:
        jr AL, park

; --- disk_boot: PDMAC chain-load of Coherent [C: docs/07 sections 13-14,
; real-ROM command log + RAM map, docs/03].
; Command block at physical 0x080000 (hd) / +0x10 (fd); doorbell = any
; nonzero write to 0x0500-0x05FF; completion byte at cb+0x0C (0xFF armed).
; Sequence: fd READ lba 2 (0x92, no floppy), hd 0x0C, hd READ lba 2
; (boot block -> 0x080400, signature 00 80 00 00), then load_kernel:
; hd READ lba 25 (root dir) -> find "coherent" -> inode sector
; lba 2+(ino-1)/8 -> 11 block slots (u16 LE, 3-byte stride from byte
; 13) -> indirect block (slot 10) read first, then nonzero direct
; slots, then nonzero u16-LE indirect entries (112 reads [C: pinned]);
; slot[0] is copied to 0x80000 (kernel entry block), the indirect
; block is read but not copied, and chain blocks i>=2 are copied from
; 0x080400 to 0x805D0+(i-2)*0x200 [C: real-boot RAM map].
; Finally install the real ROM's kernel-entry MMU table + register
; state [C: real-ROM entry snapshot] and enter the kernel at logical
; 0x300000 with FCW 0xc058.
disk_boot:
        ld r0, #0x08            ; fd READ lba 2 -> 0x080400
        ld r1, #2
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #1
        call issue
        ld r0, #0x0C            ; hd SetDriveParams, dma 0x080400
        ld r1, #0
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        ld r0, #0x08            ; hd READ lba 2 (boot block) -> 0x080400
        ld r1, #2
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        lda rr8, 0x080400       ; validate boot-block signature
        ldb r14b, @r8
        testb r14b
        jp NE, park
        inc r9, #1
        ldb r14b, @r8
        cp r6, #0x80
        jp NE, park
        inc r9, #1
        ldb r14b, @r8
        testb r14b
        jp NE, park
        inc r9, #1
        ldb r14b, @r8
        testb r14b
        jp NE, park
        ld r0, #0x08            ; hd READ lba 25 (root dir) -> 0x080400
        ld r1, #25
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        call load_kernel
        call mmu_kernel         ; full MMU table as at real-ROM kernel entry [C]
        ld r3, #0xC058
        ldctl fcw, r3           ; FCW at real-ROM kernel entry [C]
        ld r0, #0x0030          ; register state at real-ROM kernel entry [C]
        ld r1, #0x0800
        ld r2, #0x3000
        ld r3, #0x0000
        ld r4, #0x0900
        ld r5, #0xFFFF
        ld r6, #0x0100
        ld r7, #0x1258
        ld r8, #0x029E
        ld r9, #0x00E0
        ld r10, #0x0100
        ld r11, #0x1240
        ld r12, #0x00CE
        ld r13, #0x119A
        ld r14, #0x3F00
        ld r15, #0x1190
        jp AL, 0x300000         ; enter Coherent at logical 0x30:0000 [C]
        ret                     ; not reached

; --- load_kernel: structural boot-block load-table walk [C: docs/03].
; Dir sector (lba 25) already in the 0x080400 buffer.  Finds the
; "coherent" dir entry (u16 LE inode + 14-byte NUL-padded name, 16-byte
; entries), reads its inode sector lba 2+(ino-1)/8 at offset
; ((ino-1)%8)*64, then walks the 11 block slots (u16 LE at byte 13+3i):
; slot 10 (indirect block) read first, then direct slots 0..9 (zeros
; skipped), then the indirect list (u16 LE entries, zeros skipped,
; 112 reads [C: pinned from the real-ROM command log]).  Persistent
; state across issue calls lives in r10-r13/rr12 and rr2 (saved on the
; stack around read_hd); r0-r9 are scratch.  Scratch in seg 15 (never
; touched by chain copies): 0x0F0000 = inode copy, 0x0F0100 = indirect
; list.
load_kernel:
        lda rr12, 0x0805D0      ; dest pointer for chain blocks i>=2 [C]
        lda rr2, 0x080400       ; dir entry base
        ld r11, #32             ; entries per dir sector
dir_loop:
        ld r8, r2
        ld r9, r3
        ld r0, #2
        add r9, r0              ; rr8 = entry name (entry+2)
        lda rr6, kern_name
        ld r10, #8
name_cmp:
        ld r0, #0
        ld r1, #0
        ldb r8b, @r8
        ldb r9b, @r6
        cp r0, r1
        jr NE, dir_next
        inc r9, #1
        inc r7, #1
        dec r10, #1
        jr NE, name_cmp
        jr AL, dir_found
dir_next:
        ld r0, #16
        add r3, r0              ; rr2 -> next entry
        dec r11, #1
        jr NE, dir_loop
        jp AL, park             ; "coherent" not found: visible hang
dir_found:
        ld r8, r2
        ld r9, r3
        ld r0, #0
        ldb r8b, @r8            ; inode lo byte
        ld r10, r0
        inc r9, #1
        ld r0, #0
        ldb r8b, @r8            ; inode hi byte
        sla r0, #8
        or r10, r0              ; r10 = inode number
        dec r10, #1
        ld r1, r10
        ld r0, #0
        ld r2, #8
        div rr0, r2             ; r1 = (ino-1)/8, r0 = (ino-1)%8
        ld r10, r0              ; issue clobbers r0-r9: save remainder
        inc r1, #2              ; inode sector lba
        call read_hd
        ld r0, r10
        sla r0, #6              ; r0 = inode offset in sector
        lda rr8, 0x080400
        add r9, r0              ; rr8 = inode in the 0x080400 buffer
        lda rr2, 0x0F0000       ; copy the 64-byte inode to seg-15 scratch
        ld r10, #32
icopy:
        ld r0, @r8
        ld @r2, r0
        inc r9, #2
        inc r3, #2
        dec r10, #1
        jr NE, icopy
        lda rr2, 0x0F0000
        ld r0, #43              ; byte 13 + 3*10 = slot 10 (indirect)
        add r3, r0              ; rr2 = &slot[10]
        call get_u16le          ; r1 = indirect block lba
        call read_hd
        lda rr2, 0x0F0100       ; keep the indirect list in seg-15 scratch
        lda rr8, 0x080400       ; (the 0x080400 buffer is reused by reads)
        ld r10, #256
ind_save:
        ld r0, @r8
        ld @r2, r0
        inc r9, #2
        inc r3, #2
        dec r10, #1
        jr NE, ind_save
        ; indirect block is read but not copied [C: real-boot RAM map]
        lda rr2, 0x0F0000
        ld r0, #13
        add r3, r0              ; rr2 = &slot[0]
        ld r11, #10
dslot_loop:
        call get_u16le          ; r1 = slot value, rr2 -> slot+1
        ld r0, #2
        add r3, r0              ; rr2 -> next slot (3-byte stride)
        cp r1, #0
        jr E, dslot_next
        push @r14, r2           ; keep slot ptr across read_hd
        push @r14, r3
        call read_hd
        pop r3, @r14
        pop r2, @r14
        ld r0, #10
        cp r11, r0
        jr NE, dslot_norm
        push @r14, r2           ; slot[0] (kernel entry block): save the
        push @r14, r3           ; buffer to seg-15 scratch; copied to
        lda rr2, 0x0F0400       ; 0x7FFD0 after the chain (later CB
        lda rr8, 0x080400       ; writes hit 0x80000)
        ld r10, #256
ientry_save:
        ld r0, @r8
        ld @r2, r0
        inc r9, #2
        inc r3, #2
        dec r10, #1
        jr NE, ientry_save
        pop r3, @r14
        pop r2, @r14
        jr AL, dslot_next
dslot_norm:
        call copy_block
dslot_next:
        dec r11, #1
        jr NE, dslot_loop
        lda rr2, 0x0F0100       ; indirect list = seg-15 scratch copy
        ld r10, #256            ; entry count
        ld r11, #112            ; reads remaining [C: pinned]
ind_loop:
        call get_u16le          ; r1 = entry, rr2 -> entry+1
        ld r0, #1
        add r3, r0              ; rr2 -> next entry (u16, 2-byte stride)
        cp r1, #0
        jr E, ind_next
        push @r14, r2           ; keep entry ptr across read_hd
        push @r14, r3
        call read_hd
        pop r3, @r14
        pop r2, @r14
        call copy_block
        dec r11, #1
        jr E, ind_done
ind_next:
        dec r10, #1
        jr NE, ind_loop
ind_done:
        ; finalize: 0x80000..0x805CF = zeros, then entry block -> 0x7FFD0
        ; (entry stub lands at 0x80000) [C: real-boot RAM map]
        lda rr2, 0x080000
        ld r10, #0x2E8
izero:
        ld r0, #0
        ld @r2, r0
        inc r3, #2
        dec r10, #1
        jr NE, izero
        lda rr2, 0x0F0430       ; entry block bytes 0x30.. -> 0x80000
        lda rr12, 0x080000      ; (phys below 0x80000 is not populated RAM)
        ld r11, #0xE8           ; 0x1D0 bytes = 232 words
icopy2:
        ld r0, @r2
        ld @r12, r0
        inc r3, #2
        inc r13, #2
        dec r11, #1
        jr NE, icopy2
        ret

; --- read_hd: r1 = lba, single-sector hd READ into 0x080400
; (issue takes lba lo from r1 and lba mid from r6: split r1 first)
read_hd:
        ld r2, #0
        ld r3, r1
        ld r0, #0x100
        div rr2, r0             ; r3 = lba>>8, r2 = lba&0xFF
        ld r6, r3
        ld r1, r2
        ld r0, #0x08
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        ret

; --- get_u16le: u16 LE at @rr2 -> r1 (clobbers r0, r8b; rr2 -> +1)
get_u16le:
        ld r0, #0
        ldb r8b, @r2
        ld r1, r0
        inc r3, #1
        ld r0, #0
        ldb r8b, @r2
        sla r0, #8
        or r1, r0
        ret

; --- copy_block: 0x200 bytes from 0x080400 to @rr12, rr12 += 0x200
; (preserves r11 across the loop)
copy_block:
        push @r14, r11
        lda rr8, 0x080400
        ld r11, #256
cpy:
        ld r0, @r8
        ld @r12, r0
        inc r9, #2
        inc r13, #2
        dec r11, #1
        jr NE, cpy
        pop r11, @r14
        ret

; --- mmu_kernel: program the full 64-segment MMU table observed at
; real-ROM kernel entry [C] (mmu_tab at 0x700: per segment 4 bytes
; base-hi, base-lo, limit, attr), then mode = MSEN|TRNS.
mmu_kernel:
        lda rr4, mmu_tab
        ld r2, #0
mk_loop:
        ld r3, r2
        soutb 0x01FC, r11b       ; SAR = seg
        ld r3, #0
        soutb 0x20FC, r11b       ; DSC = 0
        ldb r6b, @r4
        inc r5, #1
        soutb 0x08FC, r6b        ; base high
        ldb r6b, @r4
        inc r5, #1
        soutb 0x08FC, r6b        ; base low
        ldb r6b, @r4
        inc r5, #1
        soutb 0x09FC, r6b        ; limit
        ldb r6b, @r4
        inc r5, #1
        soutb 0x0AFC, r6b        ; attr
        inc r2, #1
        ld r3, #0x40
        cp r2, r3
        jr LT, mk_loop
        ld r3, #0xC0
        soutb 0x00FC, r11b       ; mode = MSEN|TRNS
        ret

; --- issue: one PDMAC command.  in: r0=opcode, r1=lba lo, r6=lba mid,
; r2=bcnt, r3=dma lo, r4=dma mid, r5=dma hi, r7=fd flag (0=hd, 1=fd).
; Byte-register aliases: r8b..r15b = low bytes of r0..r7.
issue:
        lda rr8, 0x080000       ; CB base: physical 0x080000 = seg 8 off 0
        test r7
        jr E, iss_base
        ld r7, #0x10
        add r9, r7              ; floppy block at cb+0x10
iss_base:
        ldb @r8, r8b            ; [0] opcode
        inc r9, #1
        ld r7, #0
        ldb @r8, r15b           ; [1] lba bits 16-20 = 0
        inc r9, #1
        ldb @r8, r14b           ; [2] lba mid
        inc r9, #1
        ldb @r8, r9b            ; [3] lba lo
        inc r9, #1
        ldb @r8, r10b           ; [4] block count
        inc r9, #1
        ldb @r8, r15b           ; [5] = 0
        inc r9, #1
        ldb @r8, r13b           ; [6] dma hi
        inc r9, #1
        ldb @r8, r12b           ; [7] dma mid
        inc r9, #1
        ldb @r8, r11b           ; [8] dma lo
        inc r9, #1
        inc r9, #1
        inc r9, #1
        inc r9, #1              ; skip [9..11]
        ld r7, #0xFF
        ldb @r8, r15b           ; [0x0C] armed
        ld r7, #1
        out 0x0500, r7          ; doorbell pulse
iss_poll:
        ldb r14b, @r8           ; completion byte at cb+0x0C
        cp r6, #0xFF
        jr E, iss_poll
        ret

; --- SCC console init: WR4=0x44 (x16, 1 stop, no parity), WR3=0xC1
;     (8 bits, Rx en), WR5=0xEA (8 bits, Tx en), WR1=0 (polled)
scc_init:
        ld r2, #4
        ld r3, #0x44
        out 0x0101, r2
        out 0x0101, r3
        ld r2, #3
        ld r3, #0xC1
        out 0x0101, r2
        out 0x0101, r3
        ld r2, #5
        ld r3, #0xEA
        out 0x0101, r2
        out 0x0101, r3
        ld r2, #1
        ld r3, #0
        out 0x0101, r2
        out 0x0101, r3
        ret

; --- puts: rr4 = segmented pointer to NUL-terminated string
puts:
        ldb r6b, @r4
        testb r6b
        jr E, puts_done
        call putchar
        inc r5, #1
        jr AL, puts
puts_done:
        ret

; --- putchar: char in r6b (high byte of r6); poll byte in r7b
putchar:
        inb r7b, #0x0101
        bitb r7b, #2
        jr E, putchar
        outb 0x0111, r6b
        ret

; --- ram_size: probe segments 8..31 at offset 0 with 0x5555/0xAAAA
;     [C: docs/07 section 2, RAM_check pattern]; r8 = count
ram_size:
        lda rr2, 0x080000
        ld r8, #0
rprobe:
        ld r6, #0x5555
        ld @r2, r6
        ld r7, @r2
        cp r7, #0x5555
        jr NE, rdone
        ld r6, #0xAAAA
        ld @r2, r6
        ld r7, @r2
        cp r7, #0xAAAA
        jr NE, rdone
        inc r8, #1
        ld r6, #0x0100
        add r2, r6              ; next segment
        ld r6, #0x2000
        cp r2, r6
        jr LT, rprobe
rdone:
        ret

; --- putdec: print r0 as decimal; digits LSD-first into digbuf (RAM),
;     then emitted in reverse [C: divw rem->high word, quot->low word]
putdec:
        lda rr8, 0x080100       ; digbuf: segment 8 offset 0x100 (DRAM [C])
        ld r10, #0
pdloop:
        ld r1, r0
        ld r0, #0
        ld r2, #10
        div rr0, r2             ; r1 = quotient, r0 = remainder
        ld r3, r0
        add r3, #0x30
        ldb @r8, r11b
        inc r9, #1
        inc r10, #1
        ld r0, r1
        cp r0, #0
        jr NE, pdloop
        ld r4, #0x0800          ; cursor: segment 8 (digbuf base)
        ld r5, #0x0100
        add r5, r10             ; + digit count
        dec r5, #1              ; -> last digit
prloop:
        ldb r6b, @r4
        call putchar
        cp r5, #0x0100          ; last digit sits at the buffer base
        jr E, prdone
        dec r5, #1
        jr AL, prloop
prdone:
        ret

; --- mmu_setup: descriptor seg 0 = identity base 0 limit 0x7F;
;     seg 1 = base 0x68 (phys 0x6800) limit 0x17; segs 2..23 identity
;     limit 0xFF (1 MB DRAM; seg 7 needed for the 0x7FFD0 entry block);
;     then mode = MSEN|TRNS
;     [C: docs/07 sections 2+4, docs/06 section 5]
mmu_setup:
        ld r3, #0
        soutb 0x01FC, r11b         ; SAR = 0
        soutb 0x20FC, r11b         ; DSC = 0
        soutb 0x08FC, r11b         ; base high = 0
        soutb 0x08FC, r11b         ; base low = 0
        ld r3, #0x7F
        soutb 0x09FC, r11b         ; limit = 0x7F
        ld r3, #0
        soutb 0x0AFC, r11b         ; attr = 0
        ld r3, #1
        soutb 0x01FC, r11b         ; SAR = 1
        ld r3, #0
        soutb 0x20FC, r11b         ; DSC = 0
        soutb 0x08FC, r11b         ; base high = 0
        ld r3, #0x68
        soutb 0x08FC, r11b         ; base low = 0x68
        ld r3, #0x17
        soutb 0x09FC, r11b         ; limit = 0x17
        ld r3, #0
        soutb 0x0AFC, r11b         ; attr = 0
        ld r2, #2
mloop:
        soutb 0x01FC, r10b         ; SAR = seg
        ld r3, #0
        soutb 0x20FC, r11b         ; DSC = 0
        soutb 0x08FC, r10b         ; base high = seg (phys base = seg<<16)
        soutb 0x08FC, r11b         ; base low = 0
        ld r3, #0xFF
        soutb 0x09FC, r11b         ; limit
        ld r3, #0
        soutb 0x0AFC, r11b         ; attr
        inc r2, #1
        ld r3, #24
        cp r2, r3
        jr LT, mloop
        ld r3, #0xC0
        soutb 0x00FC, r11b         ; mode = MSEN|TRNS
        ret

; --- keyboard enable: port 0x0205 bit 0x02 [S]
kbd_enable:
        ld r3, #2
        out 0x0205, r3
        ret

; --- crtc_init: HD6845_PARAMS via ports 0x0410/0x0412, strobes 0x0418
crtc_init:
        ld r3, #0
        out 0x0418, r3
        lda rr4, crtc_tab
        ld r10, #16
cloop:
        ldb r14b, @r4
        out 0x0410, r6
        inc r5, #1
        ldb r14b, @r4
        out 0x0412, r6
        inc r5, #1
        dec r10, #1
        jr NE, cloop
        ld r3, #0x28
        out 0x0418, r3
        ret

        org 0x600
kern_name:
        ascii "coherent"
banner1:
        ascii "Commodore C900 diagnostics V1.0 (6/14/85)"
        db 13, 10, 0
msg_mem:
        ascii "Memory test: "
        db 0
msg_kok:
        ascii "K OK"
        db 13, 10, 0
crtc_tab:
        db 0,0x61, 1,0x50, 2,0x52, 3,0x0F, 4,0x19, 5,0x06
        db 6,0x19, 7,0x19, 8,0x02, 9,0x0D, 10,0x0B, 11,0x0C
        db 12,0, 13,0, 14,0, 15,0

        org 0x700
mmu_tab:
        db 0x00,0x00,0xFF,0x80, 0x17,0xE4,0xFF,0xC0, 0x02,0x00,0xFF,0x00, 0x03,0x00,0xFF,0x00, 0x04,0x00,0xFF,0x00, 0x05,0x00,0xFF,0x00, 0x06,0x00,0xFF,0x00, 0x07,0x00,0xFF,0x00
        db 0x08,0x00,0xFF,0xC0, 0x09,0x00,0xFF,0xC0, 0x0A,0x00,0xFF,0xC0, 0x0B,0x00,0xFF,0xC0, 0x0C,0x00,0xFF,0xC0, 0x0D,0x00,0xFF,0xC0, 0x0E,0x00,0xFF,0xC0, 0x0F,0x00,0xFF,0xC0
        db 0x10,0x00,0xFF,0xC0, 0x11,0x00,0xFF,0xC0, 0x12,0x00,0xFF,0xC0, 0x13,0x00,0xFF,0xC0, 0x14,0x00,0xFF,0xC0, 0x15,0x00,0xFF,0xC0, 0x16,0x00,0xFF,0xC0, 0x17,0x00,0xFF,0xC0
        db 0x18,0x00,0xFF,0xC0, 0x19,0x00,0xFF,0x00, 0x1A,0x00,0xFF,0x00, 0x1B,0x00,0xFF,0x00, 0x1C,0x00,0xFF,0x00, 0x1D,0x00,0xFF,0x00, 0x1E,0x00,0xFF,0x00, 0x1F,0x00,0xFF,0x00
        db 0x20,0x00,0xFF,0x00, 0x21,0x00,0xFF,0x00, 0x22,0x00,0xFF,0x00, 0x23,0x00,0xFF,0x00, 0x24,0x00,0xFF,0x00, 0x25,0x00,0xFF,0x00, 0x26,0x00,0xFF,0x00, 0x27,0x00,0xFF,0x00
        db 0x28,0x00,0xFF,0x00, 0x29,0x00,0xFF,0x00, 0x2A,0x00,0xFF,0x00, 0x2B,0x00,0xFF,0x00, 0x2C,0x00,0xFF,0x00, 0x2D,0x00,0xFF,0x00, 0x2E,0x00,0xFF,0x00, 0x2F,0x00,0xFF,0x00
        db 0x08,0x00,0xFF,0x03, 0x08,0xE0,0xFF,0x02, 0x32,0x00,0xFF,0x00, 0x33,0x00,0xFF,0x00, 0x34,0x00,0xFF,0x00, 0x35,0x00,0xFF,0x00, 0x36,0x00,0xFF,0x00, 0x37,0x00,0xFF,0xC0
        db 0x38,0x00,0xFF,0x00, 0x39,0x00,0xFF,0x00, 0x3A,0x00,0xFF,0x00, 0x3B,0x00,0xFF,0x00, 0x3C,0x00,0xFF,0x00, 0x3D,0x00,0xFF,0x00, 0x3E,0x00,0xFF,0xC0, 0x17,0xE4,0xFF,0xC0
