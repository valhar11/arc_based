obj-m += memreader.o

KDIR := /lib/modules/$(shell uname -r)/build
PWD := $(shell pwd)

all:
	$(MAKE) -C $(KDIR) M=$(PWD) modules

clean:
	$(MAKE) -C $(KDIR) M=$(PWD) clean

install:
	sudo insmod memreader.ko
	sudo chmod 666 /dev/memreader
	@echo "Kernel module loaded and device permissions set"

uninstall:
	sudo rmmod memreader
	@echo "Kernel module unloaded"

reload: uninstall all install
	@echo "Kernel module reloaded successfully"

status:
	@echo "Checking kernel module status..."
	@lsmod | grep memreader || echo "Module not loaded"
	@ls -l /dev/memreader 2>/dev/null || echo "Device not found"
