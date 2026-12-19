/* SPDX-License-Identifier: GPL-2.0 */
#ifndef __ASM_STACK_POINTER_H
#define __ASM_STACK_POINTER_H

/*
 * how to get the current stack pointer from C
 */
#ifdef __clang__
static inline unsigned long __read_current_sp(void)
{
	unsigned long sp;
	asm ("mov %0, sp" : "=r" (sp));
	return sp;
}
#define current_stack_pointer (__read_current_sp())
#else
register unsigned long current_stack_pointer asm ("sp");
#endif

#endif /* __ASM_STACK_POINTER_H */
