; Synthetic Commodore 900 boot ROM - stage S1 (docs/02 section 4):
; PSA + reset path + SCC channel-A/B console init + diagnostics banner.
; Console ports [C: docs/07 section 5]: status 0x0101 (bit 1 = TX ready),
; data 0x0111; WRn select via WR0 at 0x0101, then value at 0x0101.

        org 0
        dw 0xE81B, 0xC000       ; PSA: reserved word, FCW segmented+system [C]
        dw 0x0000, reset        ; reset PC longword: segment 0, offset reset

        org 0x20
reset:
        ; --- SCC init: WR4=0x44 (x16 clock, 1 stop, no parity),
        ;     WR3=0xC1 (8 bits, Rx enable), WR5=0xEA (8 bits, Tx enable),
        ;     WR1=0 (polled mode)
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
        ; --- print banner
        lda rr4, banner
        jr AL, puts
back:
park:
        jr AL, park

puts:   ; r4 = segmented pointer to NUL-terminated string
        ldb r6b, @r4
        testb r6b
        jr E, done
txwait: inb r7b, #0x0101
        bitb r7b, #2
        jr E, txwait
        outb 0x0111, r6b
        inc r5, #1
        jr AL, puts
done:
        jr AL, back

        org 0x100
banner:
        ascii "Commodore C900 diagnostics V1.0 (6/14/85)"
        db 13, 10, 0
