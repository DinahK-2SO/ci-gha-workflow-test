if(SDK_ARCHIVE_PRIOR_INCLUDE)
  include("${SDK_ARCHIVE_PRIOR_INCLUDE}")
endif()

function(mark_sdk_archive)
  if(NOT WIN32 OR NOT CMAKE_C_COMPILER_ID STREQUAL "Clang" OR NOT CMAKE_C_SIMULATE_ID STREQUAL "MSVC"
      OR NOT CMAKE_GENERATOR STREQUAL "Ninja" OR NOT SDK_ARCHIVE_TARGET MATCHES "^(libtiff|libpng|libopenjp2)$"
      OR NOT TARGET "${SDK_ARCHIVE_TARGET}")
    message(FATAL_ERROR "Expected the selected bundled Windows Ninja clang-cl codec")
  endif()
  target_compile_definitions("${SDK_ARCHIVE_TARGET}" PRIVATE WIN32_LEAN_AND_MEAN=1)
endfunction()

cmake_language(DEFER CALL mark_sdk_archive)
