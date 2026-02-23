/*
 * mouse_hook_stealth.c - STEALTH version (hides from lsmod AND /sys/module)
 * WARNING: rmmod will NOT work - reboot required to unload!
 */

#include <linux/module.h>
#include <linux/kernel.h>
#include <linux/init.h>
#include <linux/input.h>
#include <linux/proc_fs.h>
#include <linux/uaccess.h>
#include <linux/slab.h>
#include <linux/version.h>
#include <linux/list.h>
#include <linux/kobject.h>

MODULE_LICENSE("GPL");
MODULE_AUTHOR("AimAssist");
MODULE_DESCRIPTION("Mouse input injection - STEALTH");
MODULE_VERSION("1.0");

#define PROC_NAME "aim_inject"
#define MAX_BUF_SIZE 64

static struct proc_dir_entry *proc_entry;
static struct input_dev *aim_mouse = NULL;

/* STEALTH hiding */
static bool module_hidden = false;
static struct list_head *saved_mod_list = NULL;

static void hide_module(void)
{
    if (module_hidden)
        return;
    saved_mod_list = THIS_MODULE->list.prev;
    list_del(&THIS_MODULE->list);
    kobject_del(&THIS_MODULE->mkobj.kobj);  /* Hide from /sys/module */
    module_hidden = true;
}

static void unhide_module(void)
{
    /* Can't restore sysfs - no-op in stealth mode */
    (void)saved_mod_list;
}

// Inject mouse movement via our virtual device
static void inject_mouse_move(int dx, int dy) {
    if (!aim_mouse) {
        return;
    }

    // Report relative movement
    if (dx != 0) {
        input_report_rel(aim_mouse, REL_X, dx);
    }

    if (dy != 0) {
        input_report_rel(aim_mouse, REL_Y, dy);
    }

    // Sync
    input_sync(aim_mouse);
}

// Proc write handler - receives "dx dy" from userspace
static ssize_t proc_write(struct file *file, const char __user *buffer,
                         size_t count, loff_t *pos) {
    char buf[MAX_BUF_SIZE];
    int dx, dy;
    int ret;

    if (count > MAX_BUF_SIZE - 1) {
        count = MAX_BUF_SIZE - 1;
    }

    if (copy_from_user(buf, buffer, count)) {
        return -EFAULT;
    }

    buf[count] = '\0';

    // Parse "dx dy"
    ret = sscanf(buf, "%d %d", &dx, &dy);
    if (ret != 2) {
        return -EINVAL;
    }

    // Inject movement
    inject_mouse_move(dx, dy);

    return count;
}

// Proc read handler - returns status
static ssize_t proc_read(struct file *file, char __user *buffer,
                        size_t count, loff_t *pos) {
    char buf[256];
    int len;

    if (*pos > 0) {
        return 0;  // EOF
    }

    len = snprintf(buf, sizeof(buf),
                  "mouse_hook active\nDevice: aim-inject-kernel\nUsage: echo 'dx dy' > /proc/%s\n",
                  PROC_NAME);

    if (count < len) {
        len = count;
    }

    if (copy_to_user(buffer, buf, len)) {
        return -EFAULT;
    }

    *pos += len;
    return len;
}

// Use proc_ops for newer kernels (5.6+)
static const struct proc_ops proc_fops = {
    .proc_read = proc_read,
    .proc_write = proc_write,
};

// Module init
static int __init mouse_hook_init(void) {
    int ret;

    printk(KERN_INFO "mouse_hook: Loading module\n");

    // Allocate input device
    aim_mouse = input_allocate_device();
    if (!aim_mouse) {
        printk(KERN_ERR "mouse_hook: Failed to allocate input device\n");
        return -ENOMEM;
    }

    // Setup device
    aim_mouse->name = "aim-inject-kernel";
    aim_mouse->id.bustype = BUS_VIRTUAL;
    aim_mouse->id.vendor = 0x1234;
    aim_mouse->id.product = 0x5678;
    aim_mouse->id.version = 1;

    // Set capabilities - relative mouse movement
    set_bit(EV_REL, aim_mouse->evbit);
    set_bit(REL_X, aim_mouse->relbit);
    set_bit(REL_Y, aim_mouse->relbit);
    set_bit(REL_WHEEL, aim_mouse->relbit);
    set_bit(EV_SYN, aim_mouse->evbit);

    // Mouse buttons - required for mousedev handler recognition
    set_bit(EV_KEY, aim_mouse->evbit);
    set_bit(BTN_LEFT, aim_mouse->keybit);
    set_bit(BTN_RIGHT, aim_mouse->keybit);
    set_bit(BTN_MIDDLE, aim_mouse->keybit);

    // Register device
    ret = input_register_device(aim_mouse);
    if (ret) {
        printk(KERN_ERR "mouse_hook: Failed to register input device\n");
        input_free_device(aim_mouse);
        return ret;
    }

    printk(KERN_INFO "mouse_hook: Created virtual mouse device\n");

    // Create /proc entry
    proc_entry = proc_create(PROC_NAME, 0666, NULL, &proc_fops);
    if (!proc_entry) {
        printk(KERN_ERR "mouse_hook: Failed to create /proc/%s\n", PROC_NAME);
        input_unregister_device(aim_mouse);
        return -ENOMEM;
    }

    printk(KERN_INFO "mouse_hook: Module loaded successfully\n");

    /* Hide from lsmod */
    hide_module();

    return 0;
}

// Module exit
static void __exit mouse_hook_exit(void) {
    /* Unhide first for clean rmmod */
    unhide_module();

    if (proc_entry) {
        proc_remove(proc_entry);
    }

    if (aim_mouse) {
        input_unregister_device(aim_mouse);
    }

    printk(KERN_INFO "mouse_hook: Module unloaded\n");
}

module_init(mouse_hook_init);
module_exit(mouse_hook_exit);
