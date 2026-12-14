if(VENDOR_PRIOR_PROJECT_INCLUDE)
  include("${VENDOR_PRIOR_PROJECT_INCLUDE}")
endif()

function(mark_vendor_controls)
  set(dir "${CMAKE_SOURCE_DIR}/3rdparty/harfbuzz/src")
  set_property(SOURCE "${dir}/hb-common.cc" TARGET_DIRECTORY libharfbuzz
    APPEND PROPERTY COMPILE_DEFINITIONS HB_PCH_TEST_LOCAL=1)
  set_property(SOURCE "${dir}/hb-buffer.cc" TARGET_DIRECTORY libharfbuzz
    PROPERTY SKIP_PRECOMPILE_HEADERS ON)
endfunction()

cmake_language(DEFER CALL mark_vendor_controls)
