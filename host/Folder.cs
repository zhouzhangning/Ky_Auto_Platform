using System;
using System.Runtime.InteropServices;

// IFileOpenDialog gives the native searchable Windows folder picker.
internal static class Folder
{
    [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"), ClassInterface(ClassInterfaceType.None)]
    class OpenDialog { }

    [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog
    {
        [PreserveSig] int Show(IntPtr owner);
        void SetFileTypes(uint count, IntPtr specs);
        void SetFileTypeIndex(uint index);
        void GetFileTypeIndex(out uint index);
        void Advise(IntPtr events, out uint cookie);
        void Unadvise(uint cookie);
        void SetOptions(uint options);
        void GetOptions(out uint options);
        void SetDefaultFolder(IShellItem folder);
        void SetFolder(IShellItem folder);
        void GetFolder(out IShellItem folder);
        void GetCurrentSelection(out IShellItem selection);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetFileName(out IntPtr value);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        void GetResult(out IShellItem item);
    }

    [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IShellItem
    {
        void BindToHandler(IntPtr context, ref Guid handler, ref Guid iid, out IntPtr result);
        void GetParent(out IShellItem item);
        void GetDisplayName(uint format, out IntPtr name);
    }

    public static string Pick(IntPtr owner)
    {
        IFileDialog dialog = (IFileDialog)new OpenDialog();
        IShellItem item = null;
        IntPtr text = IntPtr.Zero;
        try {
            uint options;
            dialog.GetOptions(out options);
            dialog.SetOptions(options | 0x20u | 0x40u | 0x800u | 0x2000000u);
            dialog.SetTitle("选择项目文件夹");
            dialog.SetOkButtonLabel("选择此文件夹");
            int hr = dialog.Show(owner);
            if (hr == unchecked((int)0x800704C7)) return "";
            Marshal.ThrowExceptionForHR(hr);
            dialog.GetResult(out item);
            item.GetDisplayName(0x80058000u, out text);
            return Marshal.PtrToStringUni(text);
        } finally {
            if (text != IntPtr.Zero) Marshal.FreeCoTaskMem(text);
            if (item != null) Marshal.FinalReleaseComObject(item);
            Marshal.FinalReleaseComObject(dialog);
        }
    }
}
