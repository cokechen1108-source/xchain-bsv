# M0 only. Out-of-tree macOS toolchain support, scoped to three upstream TUs.
if(NOT APPLE OR NOT CMAKE_CXX_COMPILER_ID STREQUAL "AppleClang")
    message(FATAL_ERROR "This compatibility include is only for Apple Clang")
endif()
set(m0_support_dir "${CMAKE_CURRENT_LIST_DIR}")
function(m0_apply_darwin_compat)
    set(m0_src "${CMAKE_SOURCE_DIR}/src")
    set_property(SOURCE "${m0_src}/compat/glibc_sanity.cpp"
        DIRECTORY "${m0_src}" APPEND PROPERTY COMPILE_OPTIONS
        "-include" "${m0_support_dir}/darwin-memcpy.hpp")
    set_property(SOURCE "${m0_src}/net/fixed_len_multi_parser.cpp" "${m0_src}/net/tx_parser.cpp"
        DIRECTORY "${m0_src}" APPEND PROPERTY COMPILE_OPTIONS
        "-include" "${m0_support_dir}/darwin-min.hpp")
endfunction()
cmake_language(DEFER CALL m0_apply_darwin_compat)
