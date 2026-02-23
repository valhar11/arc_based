/*
 * arc_mem.c - Minimal kernel module for process memory access
 * Based on original spectre.ko analysis: uses access_process_vm()
 * Includes module hiding from lsmod and /sys/module
 */

#include <linux/module.h>
#include <linux/kernel.h>
#include <linux/miscdevice.h>
#include <linux/fs.h>
#include <linux/uaccess.h>
#include <linux/slab.h>
#include <linux/sched.h>
#include <linux/pid.h>
#include <linux/mm.h>
#include <linux/version.h>
#include <linux/list.h>
#include <linux/kobject.h>

MODULE_LICENSE("GPL");
MODULE_AUTHOR("arc");
MODULE_DESCRIPTION("Memory access module");

/* IOCTL definitions */
#define ARC_IOC_MAGIC 'A'
#define ARC_SET_PID    _IOW(ARC_IOC_MAGIC, 1, pid_t)
#define ARC_READ_MEM   _IOWR(ARC_IOC_MAGIC, 2, struct arc_mem_req)
#define ARC_WRITE_MEM  _IOW(ARC_IOC_MAGIC, 3, struct arc_mem_req)
#define ARC_UNHIDE     _IO(ARC_IOC_MAGIC, 4)

/* Memory request structure */
struct arc_mem_req {
    __u64 addr;     /* Target process address */
    __u64 buf;      /* Userspace buffer pointer */
    __u32 len;      /* Length to read/write */
    __u32 _pad;     /* Padding for alignment */
};

/* Target process PID */
static pid_t target_pid = 0;

/* Max buffer size to prevent huge allocations */
#define MAX_RW_SIZE (1024 * 1024)  /* 1MB max */

/* ============================================
 * Module Hiding
 * ============================================ */

static bool module_hidden = false;
static struct list_head *saved_mod_list = NULL;

/*
 * Hide module from lsmod and /proc/modules
 * NOTE: We only hide from module list, NOT from sysfs
 *       because sysfs restore doesn't work properly and breaks rmmod
 */
static void hide_module(void)
{
    if (module_hidden)
        return;

    /* Save list position for unhiding */
    saved_mod_list = THIS_MODULE->list.prev;

    /* Remove from module list (hides from lsmod, /proc/modules) */
    list_del(&THIS_MODULE->list);

    module_hidden = true;
}

/*
 * Unhide module - needed for clean rmmod
 */
static void unhide_module(void)
{
    if (!module_hidden)
        return;

    /* Re-add to module list */
    list_add(&THIS_MODULE->list, saved_mod_list);

    module_hidden = false;
}

/* ============================================
 * Memory Access Functions
 * ============================================ */

/*
 * Get task_struct from PID
 */
static struct task_struct *get_task_by_pid(pid_t pid)
{
    struct pid *pid_struct;
    struct task_struct *task;

    pid_struct = find_get_pid(pid);
    if (!pid_struct)
        return NULL;

    task = get_pid_task(pid_struct, PIDTYPE_PID);
    put_pid(pid_struct);

    return task;
}

/*
 * Read memory from target process
 * Uses access_process_vm with FOLL_FORCE (same as original spectre.ko)
 */
static ssize_t do_read_mem(unsigned long addr, void __user *ubuf, size_t len)
{
    struct task_struct *task;
    void *kbuf;
    ssize_t ret;

    if (target_pid == 0)
        return -EINVAL;

    if (len > MAX_RW_SIZE)
        len = MAX_RW_SIZE;

    task = get_task_by_pid(target_pid);
    if (!task)
        return -ESRCH;

    kbuf = kmalloc(len, GFP_KERNEL);
    if (!kbuf) {
        put_task_struct(task);
        return -ENOMEM;
    }

    /* Read from target process - FOLL_FORCE = 0x8 */
    ret = access_process_vm(task, addr, kbuf, len, FOLL_FORCE);

    if (ret > 0) {
        if (copy_to_user(ubuf, kbuf, ret))
            ret = -EFAULT;
    }

    kfree(kbuf);
    put_task_struct(task);

    return ret;
}

/*
 * Write memory to target process
 * Uses access_process_vm with FOLL_FORCE | FOLL_WRITE (same as original spectre.ko)
 */
static ssize_t do_write_mem(unsigned long addr, const void __user *ubuf, size_t len)
{
    struct task_struct *task;
    void *kbuf;
    ssize_t ret;

    if (target_pid == 0)
        return -EINVAL;

    if (len > MAX_RW_SIZE)
        len = MAX_RW_SIZE;

    task = get_task_by_pid(target_pid);
    if (!task)
        return -ESRCH;

    kbuf = kmalloc(len, GFP_KERNEL);
    if (!kbuf) {
        put_task_struct(task);
        return -ENOMEM;
    }

    if (copy_from_user(kbuf, ubuf, len)) {
        kfree(kbuf);
        put_task_struct(task);
        return -EFAULT;
    }

    /* Write to target process - FOLL_FORCE | FOLL_WRITE = 0x9 */
    ret = access_process_vm(task, addr, kbuf, len, FOLL_FORCE | FOLL_WRITE);

    kfree(kbuf);
    put_task_struct(task);

    return ret;
}

/*
 * IOCTL handler
 */
static long arc_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
    struct arc_mem_req req;
    pid_t pid;

    switch (cmd) {
    case ARC_SET_PID:
        if (copy_from_user(&pid, (void __user *)arg, sizeof(pid_t)))
            return -EFAULT;
        target_pid = pid;
        pr_info("arc_mem: target PID set to %d\n", target_pid);
        return 0;

    case ARC_READ_MEM:
        if (copy_from_user(&req, (void __user *)arg, sizeof(req)))
            return -EFAULT;
        return do_read_mem(req.addr, (void __user *)req.buf, req.len);

    case ARC_WRITE_MEM:
        if (copy_from_user(&req, (void __user *)arg, sizeof(req)))
            return -EFAULT;
        return do_write_mem(req.addr, (const void __user *)req.buf, req.len);

    case ARC_UNHIDE:
        unhide_module();
        return 0;

    default:
        return -ENOTTY;
    }
}

/*
 * File operations
 */
static const struct file_operations arc_fops = {
    .owner          = THIS_MODULE,
    .unlocked_ioctl = arc_ioctl,
#ifdef CONFIG_COMPAT
    .compat_ioctl   = arc_ioctl,
#endif
};

/*
 * Misc device
 */
static struct miscdevice arc_misc = {
    .minor = MISC_DYNAMIC_MINOR,
    .name  = "arc_mem",
    .fops  = &arc_fops,
    .mode  = 0666,
};

/*
 * Module init
 */
static int __init arc_mem_init(void)
{
    int ret;

    ret = misc_register(&arc_misc);
    if (ret) {
        pr_err("arc_mem: failed to register misc device: %d\n", ret);
        return ret;
    }

    pr_info("arc_mem: loaded, /dev/arc_mem ready\n");

    /* Hide module from lsmod and /sys/module */
    hide_module();

    return 0;
}

/*
 * Module exit
 */
static void __exit arc_mem_exit(void)
{
    /* Unhide first so rmmod works properly */
    unhide_module();

    misc_deregister(&arc_misc);
    pr_info("arc_mem: unloaded\n");
}

module_init(arc_mem_init);
module_exit(arc_mem_exit);
