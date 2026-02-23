cmake_minimum_required(VERSION 3.15)
project(ue5_game_research)

# Build userspace application
add_subdirectory(userspace)

# Custom target to build kernel module
add_custom_target(kernel_module
    COMMAND $(MAKE) -C ${CMAKE_CURRENT_SOURCE_DIR}/kernel_module
    COMMENT "Building kernel module"
    VERBATIM
)

# Custom target to clean kernel module
add_custom_target(kernel_module_clean
    COMMAND $(MAKE) -C ${CMAKE_CURRENT_SOURCE_DIR}/kernel_module clean
    COMMENT "Cleaning kernel module"
    VERBATIM
)

# Build everything
add_custom_target(build_all
    DEPENDS memory_dumper kernel_module
    COMMENT "Building all components"
)
