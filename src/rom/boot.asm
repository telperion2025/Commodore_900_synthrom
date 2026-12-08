; Synthetic Commodore 900 boot ROM - stage S2 (docs/02 section 4):
; S1 (PSA + reset + SCC init + banner) plus RAM sizing, Z8010 MMU setup,
; keyboard enable and CRTC (HD6845) init.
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

; --- disk_boot: PDMAC chain-load of Coherent [C: docs/07 sections 13-14].
; Command block at physical 0x080000 (hd) / +0x10 (fd); doorbell = any
; nonzero write to 0x0500-0x05FF; completion byte at cb+0x0C (0xFF armed).
; Sequence: fd READ lba 2 (0x92, no floppy), hd 0x0C, hd READ lba 2
; (boot block -> 0x080400, signature 00 80 00 00), then chain-load
; reads lba 25, lba 16 and lba 1232..1343 single-sector -> 0x080520,
; then map segment 0x30 to physical 0x80000 and enter the kernel at
; logical 0x300c8c with FCW 0xd000.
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
        ld r0, #0x08            ; hd READ lba 25 -> 0x080400
        ld r1, #25
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        ld r0, #0x08            ; hd READ lba 16 -> 0x080400
        ld r1, #16
        ld r6, #0
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        call issue
        ld r1, #0xD0             ; 112 single-sector reads lba 1232..1343,
        ld r6, #0x04             ; all to the buffer at 0x080400
        ld r10, #112             ; [C: real-ROM command log]
chain:
        ld r0, #0x08
        ld r2, #1
        ld r3, #0x00
        ld r4, #0x04
        ld r5, #0x08
        ld r7, #0
        push @r14, r1           ; save lba lo
        push @r14, r6           ; save lba mid
        call issue
        pop r6, @r14
        pop r1, @r14
        inc r1, #1              ; next lba, byte-carry into mid
        ld r7, r1
        cp r7, #0x100
        jr LT, chain_next
        ld r1, #0
        inc r6, #1
chain_next:
        dec r10, #1
        jr NE, chain
        ; map segment 0x30 -> physical 0x80000 (base = 0x80 << 8)
        ld r3, #0x30
        soutb 0x01FC, r11b
        ld r3, #0
        soutb 0x20FC, r11b
        ld r3, #0x80
        soutb 0x08FC, r11b      ; base high = 0x80
        ld r3, #0
        soutb 0x08FC, r11b      ; base low = 0
        ld r3, #0xFF
        soutb 0x09FC, r11b      ; limit
        ld r3, #0
        soutb 0x0AFC, r11b      ; attr
        ld r3, #0xD000          ; FCW = SEG|SN|VIE [C: kernel start state]
        ldctl fcw, r3
        jp AL, 0x300C8C         ; enter Coherent at logical 0x30:0xc8c
        ret                     ; not reached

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
;     seg 1 = base 0x68 (phys 0x6800) limit 0x17; segs 8..23 identity
;     limit 0xFF (1 MB DRAM); then mode = MSEN|TRNS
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
        ld r2, #8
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

        org 0x400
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
